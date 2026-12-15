"""Salida de voz: Piper TTS en streaming frase a frase + reproductor interrumpible.

Cadena: ``speak`` (frase) → cola de síntesis → Piper genera fragmentos →
cola de reproducción → ``sounddevice.OutputStream`` en bloques de ~40 ms.

``stop()`` incrementa una *época*: lo que esté en colas o en síntesis con la
época anterior se descarta, y el stream se aborta en el acto. El reproductor
anota qué frases se han reproducido **completas**, para reparar el historial
del LLM tras una interrupción (*barge-in*).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from . import earcons

log = logging.getLogger("paco.tts")


class PiperTTS:
    def __init__(self, voice_path: Path, length_scale: float = 1.0):
        from piper import PiperVoice

        if not Path(voice_path).is_file() or not Path(str(voice_path) + ".json").is_file():
            raise FileNotFoundError(f"Falta la voz Piper: {voice_path} (+ .json)")
        self.voice = PiperVoice.load(str(voice_path))
        self.sample_rate = int(self.voice.config.sample_rate)
        self._syn_config = None
        try:
            from piper import SynthesisConfig

            self._syn_config = SynthesisConfig(length_scale=length_scale)
        except ImportError:
            pass

    def stream(self, text: str) -> Iterator[np.ndarray]:
        kwargs = {"syn_config": self._syn_config} if self._syn_config is not None else {}
        for chunk in self.voice.synthesize(text, **kwargs):
            yield np.asarray(chunk.audio_float_array, dtype=np.float32)


@dataclass
class _Item:
    kind: str                 # "voice" | "earcon" | "end"
    epoch: int
    turn_id: str | None = None
    text: str = ""
    pcm: np.ndarray | None = None
    last: bool = False        # último fragmento de la frase
    meta: dict = field(default_factory=dict)


class SpeechOutput:
    """Síntesis + reproducción con dos hilos. Funciona también sin audio
    (``device=None`` o ``tts=None``): las frases se dan por "oídas" al
    instante y se muestran solo en pantalla."""

    def __init__(self, tts: PiperTTS | None, *, sample_rate: int = 22050, output_device=None,
                 earcon_volume: float = 0.35, audio_enabled: bool = True,
                 on_turn_done: Callable[[str, list[str], dict], None] | None = None,
                 mark: Callable[[str | None, str], None] | None = None):
        self.tts = tts
        self.sr = tts.sample_rate if tts else sample_rate
        self.device = output_device
        self.audio_enabled = audio_enabled
        self.on_turn_done = on_turn_done or (lambda *_: None)
        self.mark = mark or (lambda *_: None)
        self._earcons = {n: earcons.make(n, self.sr, earcon_volume) for n in earcons.NAMES}
        self._synth_q: queue.Queue = queue.Queue()
        self._play_q: queue.Queue = queue.Queue()
        self._epoch = 0
        self._lock = threading.Lock()
        self.spoken: dict[str, list[str]] = {}
        self.current_turn: str | None = None
        self.cancelled_turns: set[str] = set()
        self._playing_voice = threading.Event()
        self.last_audio_end = 0.0
        self._stream = None
        self._running = True
        self._threads = [threading.Thread(target=self._synth_loop, name="TTS-synth", daemon=True),
                         threading.Thread(target=self._play_loop, name="TTS-play", daemon=True)]
        for t in self._threads:
            t.start()

    # -- API ---------------------------------------------------------------
    def say(self, turn_id: str, text: str) -> None:
        if turn_id in self.cancelled_turns:
            return
        self._synth_q.put(_Item("voice", self._epoch, turn_id, text))

    def end_turn(self, turn_id: str, meta: dict) -> None:
        if turn_id in self.cancelled_turns:
            return
        self._synth_q.put(_Item("end", self._epoch, turn_id, meta=meta))

    def earcon(self, name: str) -> None:
        if name in self._earcons:
            self._play_q.put(_Item("earcon", self._epoch, pcm=self._earcons[name], text=name))

    def is_speaking(self) -> bool:
        return self._playing_voice.is_set() or (not self._synth_q.empty())

    def stop(self) -> tuple[str | None, list[str]]:
        """Corta en el acto y devuelve (turno, frases oídas completas)."""
        with self._lock:
            self._epoch += 1
            turn = self.current_turn
            if turn:
                self.cancelled_turns.add(turn)
            for q in (self._synth_q, self._play_q):
                try:
                    while True:
                        q.get_nowait()
                except queue.Empty:
                    pass
            if self._stream is not None:
                try:
                    self._stream.abort()
                except Exception:
                    pass
            self._playing_voice.clear()
            spoken = list(self.spoken.get(turn, [])) if turn else []
        return turn, spoken

    def close(self) -> None:
        self._running = False
        self.stop()
        self._synth_q.put(None)
        self._play_q.put(None)
        if self._stream is not None:
            try:
                self._stream.close()
            except Exception:
                pass

    # -- hilos ---------------------------------------------------------------
    def _synth_loop(self) -> None:
        while self._running:
            item = self._synth_q.get()
            if item is None:
                return
            if item.epoch != self._epoch:
                continue
            if item.kind == "end" or self.tts is None:
                self._play_q.put(item if item.kind == "end" else _Item("voice", item.epoch, item.turn_id, item.text,
                                                                        None, True))
                continue
            try:
                chunks = self.tts.stream(item.text)
                prev = None
                for pcm in chunks:
                    if item.epoch != self._epoch:
                        break
                    self.mark(item.turn_id, "t_tts_first_chunk")
                    if prev is not None:
                        self._play_q.put(_Item("voice", item.epoch, item.turn_id, item.text, prev, False))
                    prev = pcm
                if prev is not None and item.epoch == self._epoch:
                    self._play_q.put(_Item("voice", item.epoch, item.turn_id, item.text, prev, True))
            except Exception:
                log.exception("Piper falló; la frase se mostrará solo en pantalla")
                self._play_q.put(_Item("voice", item.epoch, item.turn_id, item.text, None, True))

    def _ensure_stream(self):
        if self._stream is None:
            import sounddevice as sd

            self._stream = sd.OutputStream(samplerate=self.sr, channels=1, dtype="float32",
                                           device=self.device, latency="low", blocksize=0)
        if not self._stream.active:
            self._stream.start()
        return self._stream

    def _write(self, item: _Item, pcm: np.ndarray, *, voice: bool) -> bool:
        if not self.audio_enabled:
            return True
        try:
            stream = self._ensure_stream()
        except Exception as exc:
            log.warning("Sin salida de audio (%s); se desactiva el altavoz", exc)
            self.audio_enabled = False
            return True
        step = max(256, self.sr // 25)  # ~40 ms
        for start in range(0, len(pcm), step):
            if item.epoch != self._epoch:
                return False
            try:
                stream.write(pcm[start:start + step].reshape(-1, 1))
            except Exception:
                return item.epoch == self._epoch
            if voice:
                self.mark(item.turn_id, "t_first_audio_out")
        return item.epoch == self._epoch

    def _play_loop(self) -> None:
        while self._running:
            item = self._play_q.get()
            if item is None:
                return
            if item.epoch != self._epoch:
                continue
            if item.kind == "earcon":
                self._write(item, item.pcm, voice=False)
                self.last_audio_end = time.monotonic()
                continue
            if item.kind == "end":
                spoken = list(self.spoken.get(item.turn_id, []))
                self.on_turn_done(item.turn_id, spoken, item.meta)
                if self._play_q.empty():
                    self._playing_voice.clear()
                continue
            with self._lock:
                if item.turn_id != self.current_turn:
                    self.current_turn = item.turn_id
                    self.spoken.setdefault(item.turn_id, [])
                    # olvidar turnos antiguos
                    for old in list(self.spoken)[:-5]:
                        self.spoken.pop(old, None)
            self._playing_voice.set()
            ok = True
            if item.pcm is not None:
                ok = self._write(item, item.pcm, voice=True)
            if ok and item.last and item.epoch == self._epoch:
                self.spoken[item.turn_id].append(item.text)
            self.last_audio_end = time.monotonic()
