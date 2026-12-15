"""Prueba de la misma escucha automática que utiliza la interfaz de Paco."""

import argparse
import wave
from pathlib import Path

import numpy as np

from .audio_capture import FRECUENCIA, escuchar_frase


RUTA_AUDIO = Path(__file__).resolve().parent.parent / "data" / "consulta_automatica.wav"


def escuchar_automaticamente(*, vad="silero", segundos_espera=10, ruta=RUTA_AUDIO):
    """Guardar una frase en WAV. Sin voz se conserva el archivo anterior."""
    print(f"Paco está escuchando con el detector {vad}. Puedes hablar...")
    audio = escuchar_frase(segundos_espera=segundos_espera, vad=vad)
    if audio is None:
        print("No se detectó voz. No se guardó ninguna grabación nueva.")
        return None

    # Recuperar los enteros originales del micrófono, incluido el valor -32768.
    pcm = np.clip(np.rint(audio * 32768), -32768, 32767).astype("<i2")
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(FRECUENCIA)
        archivo.writeframes(pcm.tobytes())

    print("Audio guardado en:", ruta)
    return ruta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vad", choices=("silero", "energia"), default="silero")
    escuchar_automaticamente(vad=parser.parse_args().vad)


if __name__ == "__main__":
    main()
