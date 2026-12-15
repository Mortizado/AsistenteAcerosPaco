"""Detección de actividad de voz: ``EnergyVAD`` y ``SileroVAD`` intercambiables.

Ambos exponen ``prob(block) -> float`` sobre bloques de 512 muestras float32
(32 ms a 16 kHz). El :class:`Segmenter` convierte probabilidades en eventos
de segmento y es el mismo para la aplicación y para ``scripts/eval_vad.py``.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .dsp import rms


class EnergyVAD:
    """Umbral adaptativo sobre la energía RMS.

    El suelo de ruido es la mediana de la energía de los bloques recientes
    clasificados como no-voz; el umbral es ``max(min_threshold, factor * suelo)``.
    Un *hangover* de varios bloques evita cortar entre sílabas.
    """

    name = "energy"

    def __init__(self, threshold_factor: float = 3.0, min_threshold: float = 0.004,
                 noise_window_blocks: int = 40, hangover_blocks: int = 3):
        self.factor = threshold_factor
        self.min_threshold = min_threshold
        self.noise: deque[float] = deque(maxlen=noise_window_blocks)
        self.hangover_blocks = hangover_blocks
        self._hang = 0

    @property
    def threshold(self) -> float:
        floor = float(np.median(self.noise)) if self.noise else self.min_threshold
        return max(self.min_threshold, self.factor * floor)

    def prob(self, block: np.ndarray) -> float:
        energy = rms(block)
        if len(self.noise) < 8:            # calibración inicial: asumir ruido
            self.noise.append(energy)
            return 0.0
        thr = self.threshold
        if energy > thr:
            self._hang = self.hangover_blocks
            # probabilidad suave: 0.5 en el umbral, ~1 al doble
            return float(min(1.0, 0.5 + 0.5 * (energy - thr) / thr))
        self.noise.append(energy)
        if self._hang > 0:
            self._hang -= 1
            return 0.5
        return 0.0

    def reset(self) -> None:
        self._hang = 0


class SileroVAD:
    name = "silero"

    def __init__(self, threshold: float = 0.5, neg_threshold: float = 0.35):
        import torch
        from silero_vad import load_silero_vad

        torch.set_num_threads(1)
        self.torch = torch
        self.model = load_silero_vad()
        self.threshold = threshold
        self.neg_threshold = neg_threshold

    def prob(self, block: np.ndarray) -> float:
        with self.torch.no_grad():
            return float(self.model(self.torch.from_numpy(np.ascontiguousarray(block, dtype=np.float32)), 16000).item())

    def reset(self) -> None:
        self.model.reset_states()


def create_vad(cfg, backend: str | None = None):
    backend = backend or cfg.get("vad.backend", "silero")
    if backend == "silero":
        return SileroVAD(**cfg.get("vad.silero", {}))
    if backend == "energy":
        return EnergyVAD(**cfg.get("vad.energy", {}))
    raise ValueError(f"VAD desconocido: {backend}")


@dataclass
class SegmentEvent:
    kind: str                    # "start" | "confirmed" | "barge_in" | "end" | "discard"
    block_index: int
    audio: np.ndarray | None = None
    info: dict = field(default_factory=dict)


class Segmenter:
    """Máquina de segmentación con *pre-roll*, voz mínima y silencio de cierre.

    * ``start``      primer bloque por encima de umbral (con pre-roll previo)
    * ``confirmed``  acumulada la voz mínima (``min_speech_ms``)
    * ``barge_in``   acumulada la voz necesaria para interrumpir al sistema
    * ``end``        silencio de cierre tras voz confirmada → audio del segmento
    * ``discard``    ruido corto que no llegó a ``min_speech_ms``
    """

    def __init__(self, *, block_size: int = 512, sr: int = 16000, pre_roll_ms: int = 250,
                 min_speech_ms: int = 220, end_silence_ms: int = 450, max_segment_s: float = 15.0,
                 barge_in_min_speech_ms: int = 260, on_threshold: float = 0.5, off_threshold: float = 0.35):
        ms = 1000 * block_size / sr
        self.block_ms = ms
        self.pre_roll = deque(maxlen=max(1, int(pre_roll_ms / ms)))
        self.min_speech = max(1, int(min_speech_ms / ms))
        self.end_silence = max(1, int(end_silence_ms / ms))
        self.max_blocks = int(max_segment_s * 1000 / ms)
        self.barge_blocks = max(1, int(barge_in_min_speech_ms / ms))
        self.on_thr, self.off_thr = on_threshold, off_threshold
        self.index = -1
        self._reset_segment()

    def _reset_segment(self) -> None:
        self.active = False
        self.frames: list[np.ndarray] = []
        self.voiced = 0
        self.silence = 0
        self.confirmed = False
        self.barge_sent = False
        self.last_voiced_index = -1
        self.start_index = -1

    def reset(self) -> None:
        self.pre_roll.clear()
        self._reset_segment()

    def process(self, block: np.ndarray, prob: float) -> list[SegmentEvent]:
        self.index += 1
        events: list[SegmentEvent] = []
        if not self.active:
            if prob >= self.on_thr:
                self.active = True
                self.frames = [*self.pre_roll, block]
                self.voiced = 1
                self.start_index = self.index
                self.last_voiced_index = self.index
                events.append(SegmentEvent("start", self.index))
            else:
                self.pre_roll.append(block)
            return events

        self.frames.append(block)
        if prob >= self.on_thr:
            self.voiced += 1
            self.silence = 0
            self.last_voiced_index = self.index
        elif prob < self.off_thr or self.silence:
            self.silence += 1
        if not self.confirmed and self.voiced >= self.min_speech:
            self.confirmed = True
            events.append(SegmentEvent("confirmed", self.index))
        if not self.barge_sent and self.voiced >= self.barge_blocks:
            self.barge_sent = True
            events.append(SegmentEvent("barge_in", self.index))

        if self.silence >= self.end_silence or len(self.frames) >= self.max_blocks:
            if self.confirmed:
                trailing = max(0, self.silence - 3)  # conservar ~100 ms de cola
                audio = np.concatenate(self.frames[: len(self.frames) - trailing] if trailing else self.frames)
                events.append(SegmentEvent("end", self.index, audio,
                                           {"start_index": self.start_index, "last_voiced_index": self.last_voiced_index,
                                            "voiced_blocks": self.voiced}))
            else:
                events.append(SegmentEvent("discard", self.index))
            self._reset_segment()
            self.pre_roll.clear()
        return events

    @classmethod
    def from_config(cls, cfg, backend: str | None = None) -> "Segmenter":
        backend = backend or cfg.get("vad.backend")
        on, off = (cfg.get("vad.silero.threshold", 0.5), cfg.get("vad.silero.neg_threshold", 0.35)) \
            if backend == "silero" else (0.5, 0.35)
        return cls(block_size=cfg.get("audio.block_size", 512), sr=cfg.get("audio.sample_rate", 16000),
                   pre_roll_ms=cfg.get("vad.pre_roll_ms", 250), min_speech_ms=cfg.get("vad.min_speech_ms", 220),
                   end_silence_ms=cfg.get("vad.end_silence_ms", 450), max_segment_s=cfg.get("vad.max_segment_s", 15.0),
                   barge_in_min_speech_ms=cfg.get("vad.barge_in_min_speech_ms", 260),
                   on_threshold=on, off_threshold=off)
