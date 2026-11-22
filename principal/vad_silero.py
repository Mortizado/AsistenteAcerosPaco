"""Segundo detector de voz para Asistente Paco: Silero VAD."""

import time
import wave
from pathlib import Path

import numpy as np
import torch
from silero_vad import get_speech_timestamps, load_silero_vad


# Leer la grabación que ya produce nuestro módulo audio_capture.py.
def cargar_audio(ruta_audio):
    with wave.open(str(ruta_audio), "rb") as archivo:
        frecuencia = archivo.getframerate()
        canales = archivo.getnchannels()
        bits = archivo.getsampwidth() * 8
        datos = archivo.readframes(archivo.getnframes())

    # Silero trabaja con audio mono de 8 kHz o 16 kHz.
    # En este proyecto exigimos 16 kHz y 16 bits, igual que en el Hito 2.
    if frecuencia != 16000 or canales != 1 or bits != 16:
        raise ValueError("El WAV debe ser mono, de 16000 Hz y de 16 bits.")

    # Convertir PCM int16 en valores decimales normalizados entre -1 y 1.
    muestras = np.frombuffer(datos, dtype=np.int16)
    audio = muestras.astype(np.float32) / 32768.0
    return torch.from_numpy(audio), frecuencia


# Analizar una grabación utilizando el segundo detector VAD.
def detectar_voz_silero(ruta_audio):
    audio, frecuencia = cargar_audio(ruta_audio)

    # Cargar el modelo neuronal local. La primera carga puede tardar más.
    inicio_carga = time.perf_counter()
    modelo = load_silero_vad()
    tiempo_carga_ms = (time.perf_counter() - inicio_carga) * 1000

    # Cronometrar solo la detección, sin incluir la carga del modelo.
    inicio_deteccion = time.perf_counter()
    intervalos = get_speech_timestamps(
        audio,
        modelo,
        sampling_rate=frecuencia,
        threshold=0.5,
        min_speech_duration_ms=200,
        min_silence_duration_ms=150,
        return_seconds=True,
    )
    tiempo_deteccion_ms = (time.perf_counter() - inicio_deteccion) * 1000

    print(f"Tiempo de carga del modelo: {tiempo_carga_ms:.1f} ms")
    print(f"Tiempo de análisis del WAV: {tiempo_deteccion_ms:.1f} ms")

    if not intervalos:
        print("Silero: no se detectó voz.")
    else:
        for numero, intervalo in enumerate(intervalos, start=1):
            print(
                f"Silero - tramo {numero}: "
                f"desde {intervalo['start']:.2f} s "
                f"hasta {intervalo['end']:.2f} s"
            )

    return intervalos


if __name__ == "__main__":
    raiz_proyecto = Path(__file__).resolve().parent.parent
    ruta = raiz_proyecto / "data" / "audio_prueba.wav"

    if ruta.exists():
        detectar_voz_silero(ruta)
    else:
        print("No existe data/audio_prueba.wav. Graba primero con audio_capture.py.")
