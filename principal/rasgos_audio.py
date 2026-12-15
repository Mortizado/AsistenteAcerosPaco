"""Análisis por ventanas de la misma señal que recibe Whisper."""
from functools import lru_cache
import numpy as np

from .audio_capture import FRECUENCIA

VENTANA = 1024
SALTO = 256


@lru_cache(maxsize=1)
def _filtros():
    # Banco triangular de 40 filtros Mel y transformada coseno ortonormal.
    limite = 2595 * np.log10(1 + FRECUENCIA / 1400)
    puntos = 700 * (10 ** (np.linspace(0, limite, 42) / 2595) - 1)
    hz = np.fft.rfftfreq(VENTANA, 1 / FRECUENCIA)
    banco = []
    for a, b, c in zip(puntos, puntos[1:], puntos[2:]):
        banco.append(np.maximum(0, np.minimum((hz-a)/(b-a), (c-hz)/(c-b))))
    cosenos = np.cos(np.pi / 40 * np.arange(13)[:, None] * (np.arange(40)+0.5))
    cosenos *= np.sqrt(2 / 40)
    cosenos[0] /= np.sqrt(2)
    return np.asarray(banco), cosenos


def analizar(audio):
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim != 1 or not audio.size:
        raise ValueError("Hace falta audio mono no vacío")
    try:
        import librosa
        stft = librosa.stft(audio, n_fft=VENTANA, hop_length=SALTO)
        rms = librosa.feature.rms(y=audio, frame_length=VENTANA, hop_length=SALTO)[0]
        mel = librosa.feature.melspectrogram(S=np.abs(stft)**2, n_fft=VENTANA,
                sr=FRECUENCIA, n_mels=40, htk=True, norm=None)
        mfcc = librosa.feature.mfcc(S=librosa.power_to_db(mel), n_mfcc=13)
        motor = "librosa"
    except ImportError:
        extendido = np.pad(audio, VENTANA // 2)
        bloques = np.lib.stride_tricks.sliding_window_view(extendido, VENTANA)[::SALTO]
        rms = np.sqrt(np.mean(bloques**2, axis=1))
        stft = np.fft.rfft(bloques * np.hanning(VENTANA + 1)[:-1], axis=1).T
        banco, cosenos = _filtros()
        db = 10 * np.log10(np.maximum(banco @ (np.abs(stft)**2), 1e-10))
        mfcc = cosenos @ np.maximum(db, db.max() - 80)
        motor = "NumPy"
    magnitud = np.abs(stft)
    espectro = 20 * np.log10(np.maximum(magnitud / max(1e-8, float(magnitud.max())), 1e-4))
    return rms, mfcc, espectro, motor
