"""Earcons sintéticos para los estados del asistente.

Cuatro firmas distinguibles también por quien oye mal (contorno + timbre,
no solo tono): ``escuchando`` (subida), ``procesando`` (pulso suave),
``confirmado`` (dos notas ascendentes) y ``error`` (bajada grave áspera).
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

NAMES = ("escuchando", "procesando", "confirmado", "error")


def _tone(freqs: list[tuple[float, float]], sr: int, *, harmonics: float = 0.0) -> np.ndarray:
    parts = []
    for freq, dur in freqs:
        t = np.arange(int(sr * dur)) / sr
        wave_ = np.sin(2 * np.pi * freq * t)
        if harmonics:
            wave_ += harmonics * np.sign(np.sin(2 * np.pi * freq * t))  # timbre áspero
        fade = min(len(t) // 4, int(sr * 0.012))
        env = np.ones_like(t)
        if fade:
            env[:fade] = np.linspace(0, 1, fade)
            env[-fade:] = np.linspace(1, 0, fade)
        parts.append(wave_ * env)
    signal = np.concatenate(parts)
    return (signal / max(1e-9, np.max(np.abs(signal)))).astype(np.float32)


def make(name: str, sr: int, volume: float = 0.35) -> np.ndarray:
    if name == "escuchando":
        sig = _tone([(660, 0.07), (990, 0.09)], sr)
    elif name == "procesando":
        sig = _tone([(520, 0.06)], sr)
    elif name == "confirmado":
        sig = _tone([(784, 0.08), (0, 0.02), (1175, 0.11)], sr)
    elif name == "error":
        sig = _tone([(392, 0.11), (262, 0.16)], sr, harmonics=0.25)
    else:
        raise ValueError(f"Earcon desconocido: {name}")
    return sig * float(volume)


def export_wavs(out_dir: Path, sr: int = 22050) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name in NAMES:
        pcm = (make(name, sr, 0.8) * 32767).astype(np.int16)
        path = out_dir / f"{name}.wav"
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        paths.append(path)
    return paths
