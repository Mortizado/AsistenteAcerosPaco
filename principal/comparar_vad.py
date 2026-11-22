"""Comparar ambos VAD con la misma grabación de Asistente Paco.

Ejemplos:
    py -m principal.comparar_vad --tipo voz
    py -m principal.comparar_vad --tipo silencio
"""

import argparse
import csv
import io
import statistics
import time
from contextlib import redirect_stdout
from pathlib import Path

from silero_vad import get_speech_timestamps, load_silero_vad

from .vad_energia import detectar_voz
from .vad_silero import cargar_audio


# Cronometrar varias ejecuciones para no depender de un único tiempo.
def medir(funcion, repeticiones=5):
    tiempos = []
    intervalos = []
    for _ in range(repeticiones):
        inicio = time.perf_counter()
        intervalos = funcion()
        tiempos.append((time.perf_counter() - inicio) * 1000)
    return intervalos, statistics.median(tiempos)


def main():
    parser = argparse.ArgumentParser(description="Comparación de detectores VAD")
    parser.add_argument(
        "--tipo", choices=["voz", "silencio", "ruido"], required=True,
        help="Etiqueta real del audio: voz, silencio o ruido sin voz",
    )
    parser.add_argument(
        "--archivo", default="data/audio_prueba.wav",
        help="Ruta del WAV, relativa a AsistentePaco o absoluta",
    )
    args = parser.parse_args()

    raiz = Path(__file__).resolve().parent.parent
    ruta_audio = Path(args.archivo)
    if not ruta_audio.is_absolute():
        ruta_audio = raiz / ruta_audio
    if not ruta_audio.exists():
        print("Primero graba data/audio_prueba.wav con audio_capture.py.")
        return

    # Cargar Silero una sola vez; esto es preparación, no detección.
    inicio_carga = time.perf_counter()
    modelo = load_silero_vad()
    tiempo_carga = (time.perf_counter() - inicio_carga) * 1000

    # Ambos analizadores leen EXACTAMENTE el mismo archivo WAV.
    # Silenciamos los mensajes repetidos de la función de energía.
    def ejecutar_energia():
        with redirect_stdout(io.StringIO()):
            return detectar_voz(ruta_audio)

    def ejecutar_silero():
        audio, frecuencia = cargar_audio(ruta_audio)
        return get_speech_timestamps(
            audio, modelo, sampling_rate=frecuencia,
            threshold=0.5, min_speech_duration_ms=200,
            min_silence_duration_ms=150, return_seconds=True,
        )

    # Calentamiento: la primera inferencia suele tardar más.
    ejecutar_energia()
    ejecutar_silero()

    energia, ms_energia = medir(ejecutar_energia)
    silero, ms_silero = medir(ejecutar_silero)

    print(f"\nTipo de grabación: {args.tipo}")
    print("Archivo analizado:", ruta_audio)
    print(f"Silero: carga inicial del modelo = {tiempo_carga:.1f} ms")
    print("Tiempo mediano de 5 ejecuciones (lectura WAV incluida):")
    print(f"  Energía: {ms_energia:.1f} ms")
    print(f"  Silero:  {ms_silero:.1f} ms (modelo ya cargado)")

    print("\nIntervalos detectados:")
    print("  Energía:", energia if energia else "ninguno")
    print("  Silero: ", [
        (round(i["start"], 2), round(i["end"], 2)) for i in silero
    ] if silero else "ninguno")

    # Si sabemos que la grabación NO contiene habla, toda detección
    # constituye un posible falso positivo (a revisar escuchando el WAV).
    if args.tipo in ("silencio", "ruido"):
        print("\nPosibles falsos positivos:")
        print("  Energía:", len(energia))
        print("  Silero: ", len(silero))

    # Guardar una fila por prueba para preparar el informe técnico.
    ruta_csv = raiz / "data" / "resultados_vad.csv"
    nuevo = not ruta_csv.exists()
    with ruta_csv.open("a", encoding="utf-8", newline="") as archivo:
        escritor = csv.writer(archivo)
        if nuevo:
            escritor.writerow([
                "tipo", "archivo", "energia_ms", "silero_ms",
                "energia_tramos", "silero_tramos", "silero_carga_ms",
            ])
        escritor.writerow([
            args.tipo, str(ruta_audio), round(ms_energia, 2),
            round(ms_silero, 2), len(energia), len(silero),
            round(tiempo_carga, 2),
        ])
    print("\nResultados guardados en:", ruta_csv)


if __name__ == "__main__":
    main()
