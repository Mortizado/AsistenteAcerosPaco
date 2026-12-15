"""Comparar dos anchos de búsqueda con los mismos WAV y el modelo ya cargado."""
import argparse
from contextlib import redirect_stdout
import csv
from io import StringIO
from pathlib import Path
from statistics import median
from time import perf_counter
import wave

import numpy as np
from .reconocedor_voz import precargar_reconocedor, transcribir_frase


def cargar(ruta):
    with wave.open(str(ruta)) as wav:
        if wav.getparams()[:3] != (1, 2, 16000):
            raise ValueError(f"{ruta} debe ser WAV mono de 16 bits y 16 kHz")
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768


def medir(audio, ancho):
    with redirect_stdout(StringIO()):
        inicio = perf_counter()
        emma = transcribir_frase(audio, beam_size=ancho)
        ms = (perf_counter() - inicio) * 1000
    dato = emma["interpretation"] if emma else {}
    return round(ms, 1), dato.get("text", ""), round(dato.get("confidence", 0), 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", nargs="*", type=Path, default=[
        Path("data/activacion_prueba.wav"), Path("data/consulta_automatica.wav")])
    parser.add_argument("--repeticiones", type=int, default=6)
    parser.add_argument("--salida", type=Path, default=Path("data/comparacion_whisper.csv"))
    args = parser.parse_args()
    if args.repeticiones < 1:
        parser.error("Se necesita al menos una repetición")
    audios = [(ruta, cargar(ruta)) for ruta in args.wav]
    precargar_reconocedor()
    for ancho in (5, 1):
        medir(audios[0][1], ancho)
    tiempos = {5: [], 1: []}
    with args.salida.open("w", encoding="utf-8", newline="") as archivo:
        csv_out = csv.writer(archivo)
        csv_out.writerow(["wav", "ronda", "beam_size", "whisper_ms", "texto", "confianza"])
        for i in range(args.repeticiones):
            for ruta, audio in audios:
                for ancho in ((5, 1) if i % 2 == 0 else (1, 5)):
                    ms, texto, confianza = medir(audio, ancho)
                    tiempos[ancho].append(ms)
                    csv_out.writerow([ruta.name, i + 1, ancho, ms, texto, confianza])
    for ancho, serie in tiempos.items():
        print(f"beam_size={ancho}: mediana {median(serie):.1f} ms ({len(serie)} medidas)")
    print(f"Resultados: {args.salida}")


if __name__ == "__main__":
    main()
