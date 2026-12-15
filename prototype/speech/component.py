"""SpeechModalityComponent: entrada y salida de voz en hilos propios.

Hilos:

1. **captura** (callback de ``sounddevice``): copia bloques de 512 muestras
   (32 ms, 16 kHz, int16 mono) a una cola. No hace nada más.
2. **análisis**: rasgos (RMS + mel + MFCC → GUI), VAD, segmentación y
   detección de *barge-in*.
3. **ASR**: faster-whisper sobre segmentos confirmados → EMMA →
   ``DoneNotification`` al InteractionManager.
4. **síntesis** y 5. **reproducción** (ver :mod:`.tts`).

Control de eco (``audio.anti_echo_mode``):

* ``mute_vad_on_tts`` (altavoz): mientras suena el sistema, y durante
  ``echo_tail_ms`` después, el VAD no recibe audio. Evita que Paco se
  interrumpa a sí mismo; el *barge-in* por voz solo es posible mientras el LLM
  piensa (sin audio). Siempre se puede interrumpir con Esc o el botón.
* ``headset_full_duplex`` (auriculares/casco): el VAD escucha siempre y la voz
  del usuario corta la respuesta en curso (*barge-in* completo).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid

import numpy as np

from ..mmi.bus import EventBus, extension
from ..mmi.emma import make_emma
from ..mmi.modality import IM_NAME, ModalityComponent
from ..telemetry import LatencyTracker
from .tts import PiperTTS, SpeechOutput
from .vad import Segmenter, create_vad

log = logging.getLogger("paco.speech")

# Nombres que ve el usuario (los mismos que en la interfaz anterior).
VAD_LABELS = {"silero": "neuronal (Silero)", "energy": "por energía"}


class SpeechModalityComponent(ModalityComponent):
    def __init__(self, bus: EventBus, cfg, *, vocabulary: list[str], tracker: LatencyTracker,
                 forms: dict[str, str] | None = None,
                 enable_input: bool = True, enable_output: bool = True):
        super().__init__("speech", bus)
        self.cfg = cfg
        self.tracker = tracker
        self.sr = int(cfg["audio.sample_rate"])
        self.block = int(cfg["audio.block_size"])
        self.anti_echo = cfg["audio.anti_echo_mode"]
        self.echo_tail = float(cfg.get("audio.echo_tail_ms", 250)) / 1000
        self.vocabulary = vocabulary
        self.forms = forms or {}
        self.enable_input = enable_input
        self.im_state = "inactivo"
        self.status = "apagado"
        self.errors: list[str] = []
        self._blocks: queue.Queue = queue.Queue(maxsize=200)
        self._segments: queue.Queue = queue.Queue(maxsize=8)
        self._running = False
        self._stream = None
        self._threads: list[threading.Thread] = []
        self._frame_interval = 1.0 / max(1, int(cfg.get("audio.spectrogram.fps_limit", 30)))
        self._last_frame = 0.0
        self.asr = None
        self._vad_request: str | None = None
        self.blocks_processed = 0
        self.vad = None
        self.features = None

        tts = None
        if enable_output and cfg.get("tts.enabled", True):
            try:
                tts = PiperTTS(cfg.path("paths.piper_voice"), float(cfg.get("tts.length_scale", 1.0)))
            except Exception as exc:  # piper no instalado o voz ausente → solo pantalla
                self.errors.append(f"TTS no disponible: {exc}")
                log.warning("TTS no disponible (%s): las respuestas se mostrarán solo en pantalla", exc)
        self.output = SpeechOutput(tts, output_device=cfg.get("audio.output_device"),
                                   earcon_volume=float(cfg.get("tts.earcons_volume", 0.35)),
                                   audio_enabled=enable_output, on_turn_done=self._on_turn_done,
                                   mark=tracker.mark)

    # ------------------------------------------------------------------
    # Arranque
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Pide contexto al IM; la captura arranca al recibir StartRequest."""
        self.request_context()

    def on_start(self, event) -> None:
        if self._running or not self.enable_input:
            return
        self._running = True
        t = threading.Thread(target=self._boot_input, name="Speech-boot", daemon=True)
        t.start()
        self._threads.append(t)

    def _set_status(self, text: str) -> None:
        self.status = text
        log.info("Voz: %s", text)
        self.bus.publish(extension("speech_status", source=self.name, target="*", context=self.context, text=text))

    def _boot_input(self) -> None:
        try:
            self._set_status("Cargando detector de voz…")
            self.vad = create_vad(self.cfg)
            self.segmenter = Segmenter.from_config(self.cfg)
            if self.cfg.get("audio.spectrogram.enabled", True):
                try:
                    from .dsp import FeatureExtractor

                    self.features = FeatureExtractor(self.sr, self.block, int(self.cfg.get("audio.spectrogram.n_mels", 40)),
                                                     int(self.cfg.get("audio.spectrogram.n_mfcc", 13)))
                except Exception as exc:
                    self.errors.append(f"Espectrograma no disponible: {exc}")
            self._set_status("Cargando Whisper…")
            from .asr import WhisperASR

            self.asr = WhisperASR(self.cfg, self.vocabulary, self.forms)
            self.asr.load()
            self.asr.warmup()
        except Exception as exc:
            self.errors.append(f"Entrada de voz no disponible: {exc}")
            log.exception("No se pudo iniciar la entrada de voz")
            self._set_status(f"Voz desactivada: {exc}")
            self._running = False
            return
        for target, name in ((self._analysis_loop, "Speech-VAD"), (self._asr_loop, "Speech-ASR")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        try:
            import sounddevice as sd

            self._stream = sd.InputStream(samplerate=self.sr, channels=1, dtype="int16", blocksize=self.block,
                                          device=self.cfg.get("audio.input_device"), callback=self._callback)
            self._stream.start()
            self._set_status(f"Micrófono activo · VAD {VAD_LABELS[self.vad.name]} · eco: {self.anti_echo}")
        except Exception as exc:
            self.errors.append(f"Micrófono no disponible: {exc}")
            self._set_status(f"Micrófono no disponible: {exc}")
            self._running = False

    def shutdown(self) -> None:
        self._running = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
        self._blocks.put(None)
        self._segments.put(None)
        self.output.close()

    # ------------------------------------------------------------------
    # Captura y análisis
    # ------------------------------------------------------------------
    def _callback(self, indata, frames, time_info, status) -> None:  # hilo de PortAudio
        try:
            self._blocks.put_nowait((indata[:, 0].astype(np.float32) / 32768.0, time.perf_counter(), bool(status)))
        except queue.Full:
            pass  # preferimos perder un bloque a bloquear el driver

    def feed_block(self, block: np.ndarray, t: float | None = None) -> None:
        """Inyecta audio (pruebas o evaluación) por la misma ruta que el micro."""
        self._blocks.put((np.asarray(block, dtype=np.float32), t or time.perf_counter(), False))

    def _muted(self) -> bool:
        if self.anti_echo != "mute_vad_on_tts":
            return False
        return self.output.is_speaking() or (time.monotonic() - self.output.last_audio_end) < self.echo_tail

    def request_vad(self, backend: str) -> None:
        """Pide cambiar de VAD; se aplica en el hilo de análisis entre dos bloques."""
        if backend not in ("silero", "energy"):
            raise ValueError(f"VAD desconocido: {backend}")
        self._vad_request = backend
        if not self._running:          # sin captura activa: basta con recordar la preferencia
            self._switch_vad()

    def _switch_vad(self) -> None:
        backend, self._vad_request = self._vad_request, None
        if backend is None or (self.vad is not None and self.vad.name == backend):
            return
        self.cfg.set("vad.backend", backend)
        if self.vad is None:           # la entrada aún no ha arrancado: se usará al arrancar
            return
        try:
            self.vad = create_vad(self.cfg, backend)
            self.segmenter = Segmenter.from_config(self.cfg, backend)
            self._set_status(f"Micrófono activo · VAD {VAD_LABELS[backend]} · eco: {self.anti_echo}")
        except Exception as exc:
            self.errors.append(f"No se pudo cambiar a VAD {backend}: {exc}")
            self._set_status(f"No se pudo cambiar de VAD ({exc}); sigue {VAD_LABELS[self.vad.name]}")

    def _analysis_loop(self) -> None:
        last_voiced_t = 0.0
        was_muted = False
        while self._running:
            item = self._blocks.get()
            if item is None:
                return
            if self._vad_request is not None:
                self._switch_vad()
            block, t, overflow = item
            if self.features is not None and t - self._last_frame >= self._frame_interval:
                self._last_frame = t
                try:
                    feat = self.features(block)
                    self.bus.publish(extension("audio_frame", source=self.name, target="gui", context=self.context,
                                               muted=self._muted(), **feat))
                except Exception:
                    self.features = None
            muted = self._muted()
            if muted:
                if not was_muted:
                    self.segmenter.reset()
                    self.vad.reset()
                was_muted = True
                continue
            was_muted = False
            if overflow:
                continue
            prob = self.vad.prob(block)
            self.blocks_processed += 1
            if prob >= 0.5:
                last_voiced_t = t
            for ev in self.segmenter.process(block, prob):
                if ev.kind == "confirmed":
                    self.send_extension("speech_start")
                elif ev.kind == "barge_in":
                    self._maybe_barge_in()
                elif ev.kind == "end":
                    turn_id = f"t-{uuid.uuid4().hex[:8]}"
                    t_end = last_voiced_t + self.block / self.sr
                    self.tracker.mark(turn_id, "t_speech_end", t_end)
                    self.tracker.meta(turn_id, vad=self.vad.name, anti_echo=self.anti_echo,
                                      vad_decision_ms=round((time.perf_counter() - t_end) * 1000, 1))
                    try:
                        self._segments.put_nowait((turn_id, ev.audio, t_end))
                    except queue.Full:
                        self.tracker.discard(turn_id)

    def _maybe_barge_in(self) -> None:
        speaking = self.output.is_speaking()
        thinking = self.im_state in ("procesando", "ejecutando")
        if not (speaking or thinking):
            return
        turn_id, spoken = self.output.stop()      # corte inmediato, sin esperar al IM
        self.log.info("Barge-in: turno %s, oídas %d frases", turn_id, len(spoken))
        self.send_cancel(reason="barge_in", turn_id=turn_id, spoken=spoken)

    def _asr_loop(self) -> None:
        while self._running:
            item = self._segments.get()
            if item is None:
                return
            turn_id, audio, t_end = item
            try:
                result = self.asr.transcribe(audio)
            except Exception as exc:
                log.exception("Whisper falló")
                self.errors.append(str(exc))
                result = None
            self.tracker.mark(turn_id, "t_asr_done")
            if result is None:
                self.tracker.discard(turn_id)
                continue
            now_ms = int(time.time() * 1000)
            dur_ms = int(1000 * len(audio) / self.sr)
            emma = make_emma(modality="voice", confidence=result["confidence"], tokens=result["text"],
                             alternatives=result["alternatives"], start_ms=now_ms - dur_ms, end_ms=now_ms,
                             process=result["model"], lang=self.cfg.get("asr.language", "es"),
                             info={"turn_id": turn_id, "asr_ms": result["asr_ms"], "audio_ms": dur_ms,
                                   "vad": self.vad.name})
            self.bus.publish(extension("transcript", source=self.name, target="gui", context=self.context,
                                       text=result["text"], confidence=result["confidence"]))
            self.send_done(emma)

    # ------------------------------------------------------------------
    # Salida (eventos del IM)
    # ------------------------------------------------------------------
    def on_extension(self, event) -> None:
        data = event.get("data", {})
        name = data.get("name")
        if name == "speak":
            self.output.say(data["turn_id"], data["text"])
        elif name == "speak_end":
            self.output.end_turn(data["turn_id"], {"expect_reply": data.get("expect_reply", False)})
        elif name == "earcon":
            self.output.earcon(data["earcon"])
        elif name == "status":
            self.im_state = data.get("state", self.im_state)
        elif name == "set_vad":
            self.request_vad(data["backend"])

    def on_cancel(self, event) -> dict:
        if event.get("source") != IM_NAME:
            return {}
        turn_id, spoken = self.output.stop()
        return {"turn_id": turn_id, "spoken": spoken} if turn_id else {}

    def _on_turn_done(self, turn_id: str, spoken: list[str], meta: dict) -> None:
        self.send_extension("output_done", turn_id=turn_id, spoken=spoken, **meta)
