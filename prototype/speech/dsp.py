"""Rasgos de audio por trama para el espectrograma en tiempo real.

Por cada bloque de 32 ms (512 muestras a 16 kHz) se calcula: energía RMS,
espectro mel en dB y coeficientes MFCC con librosa. El resultado son listas
cortas de floats que viajan por el bus hasta la GUI.
"""

from __future__ import annotations

import numpy as np


class FeatureExtractor:
    def __init__(self, sr: int = 16000, n_fft: int = 512, n_mels: int = 40, n_mfcc: int = 13):
        import librosa  # import diferido: tarda en cargar y solo hace falta aquí

        self.librosa = librosa
        self.sr, self.n_fft, self.n_mfcc = sr, n_fft, n_mfcc
        self.window = np.hanning(n_fft).astype(np.float32)
        self.mel_fb = librosa.filters.mel(sr=sr, n_fft=n_fft, n_mels=n_mels, fmin=60, fmax=sr // 2)

    def __call__(self, block: np.ndarray) -> dict:
        x = np.asarray(block, dtype=np.float32)
        if len(x) < self.n_fft:
            x = np.pad(x, (0, self.n_fft - len(x)))
        rms = float(np.sqrt(np.mean(x ** 2) + 1e-12))
        power = np.abs(np.fft.rfft(x[: self.n_fft] * self.window)) ** 2
        mel = self.mel_fb @ power
        mel_db = self.librosa.power_to_db(mel[:, None], ref=1.0, top_db=90.0)
        mfcc = self.librosa.feature.mfcc(S=mel_db, n_mfcc=self.n_mfcc)[:, 0]
        return {"rms": rms, "mel_db": mel_db[:, 0].round(1).tolist(), "mfcc": mfcc.round(2).tolist()}


def rms(block: np.ndarray) -> float:
    x = np.asarray(block, dtype=np.float32)
    return float(np.sqrt(np.mean(x ** 2) + 1e-12))
