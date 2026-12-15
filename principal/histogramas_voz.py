"""Generar histogramas a partir de los turnos registrados por la interfaz."""

import argparse
import csv
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actual = Path("data/latencia_voz_v2.csv")
    parser.add_argument("--csv", type=Path, default=actual if actual.exists() else Path("data/latencia_voz.csv"))
    parser.add_argument("--salida", type=Path, default=Path("data/histogramas_voz.png"))
    args = parser.parse_args()

    try:
        with args.csv.open(encoding="utf-8", newline="") as archivo:
            lector = csv.DictReader(archivo)
            etapas = {nombre: [] for nombre in lector.fieldnames or () if nombre.endswith("_ms")}
            for fila in lector:
                for etapa, serie in etapas.items():
                    if fila[etapa]:
                        serie.append(float(fila[etapa]))
    except (OSError, ValueError) as error:
        parser.error(str(error))

    etapas = {etapa: serie for etapa, serie in etapas.items() if serie}
    if not etapas:
        parser.error("No hay mediciones. Prueba primero varias consultas desde la interfaz.")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figura, ejes = plt.subplots(len(etapas), figsize=(8, 2.4 * len(etapas)), squeeze=False)
    for eje, (etapa, serie) in zip(ejes[:, 0], etapas.items()):
        eje.hist(serie, bins="auto")
        eje.set_title(f"{etapa.removesuffix('_ms').replace('_', ' ').capitalize()} ({len(serie)} turnos)")
        eje.set_xlabel("Milisegundos")
        eje.set_ylabel("Turnos")
        if etapa == "habla_a_audio_ms":
            eje.axvline(800, color="tab:red", linestyle="--", label="Objetivo de referencia")
            eje.legend()
    figura.tight_layout()
    figura.savefig(args.salida, dpi=160)
    plt.close(figura)
    print(f"Histogramas guardados en {args.salida}")


if __name__ == "__main__":
    main()
