"""Comparar umbrales con datos de desarrollo y comprobarlos en frases reservadas."""
import argparse
import csv
import json
from pathlib import Path
from math import isfinite

DATOS = Path(__file__).resolve().parents[1] / "data"
INICIALES = (0.50, 0.80)
RESERVA = {5, 10, 15}


def umbrales(ruta=None):
    ruta = ruta or DATOS / "umbrales.json"
    if not ruta.is_file():
        return INICIALES
    try:
        config = json.loads(ruta.read_text(encoding="utf8"))
        a, b = float(config["cmin"]), float(config["cmax"])
        if 0 <= a < b <= 1:
            return a, b
    except (OSError, ValueError, KeyError, TypeError):
        pass
    print("Configuración de confianza incorrecta. Se usarán los umbrales iniciales.")
    return INICIALES


def separar(filas):
    from .corpus_voz import FRASES, CONDICIONES, palabras
    esperadas = {(p, c, i): frase for p, frases in FRASES.items()
                 for c in CONDICIONES for i, frase in enumerate(frases, 1)}
    grupos = {"ajuste": [], "reserva": []}
    for f in filas:
        n = int(f["numero"])
        clave = (f["persona"], f["ambiente"], n)
        if esperadas.pop(clave, None) != f["referencia"]:
            raise ValueError("Referencia distinta, duplicada o desconocida. Repite la evaluación.")
        valor = float(f["confianza"]) if f["confianza"] else None
        if valor is not None and (not isfinite(valor) or not 0 <= valor <= 1):
            raise ValueError("La confianza debe estar entre 0 y 1.")
        error = palabras(f["referencia"]) != palabras(f["reconocido"])
        grupo = "reserva" if n in RESERVA else "ajuste"
        grupos[grupo].append((valor, error))
    if esperadas:
        raise ValueError(f"Faltan {len(esperadas)} tomas en detalle.csv. Se conservan los umbrales.")
    return grupos


def simular(muestras, limites):
    a, b = limites
    repeticiones = confirmaciones = errores = aceptadas = correcciones = 0
    for confianza, fallo in muestras:
        if confianza is None or confianza < a:
            repeticiones += 1
        elif confianza < b:
            confirmaciones += 1
            correcciones += int(fallo)
        else:
            aceptadas += 1
            errores += int(fallo)
    # Coste de diseño en unidades relativas. Nunca autoriza un guardado.
    coste = 2 * repeticiones + confirmaciones + 2 * correcciones + 5 * errores
    return dict(cmin=a, cmax=b, n=len(muestras), repetir=repeticiones,
                confirmar=confirmaciones, corregir=correcciones, aceptar=aceptadas, errores_aceptados=errores, coste=coste)


def comparar(filas):
    grupos = separar(filas)
    ajuste = grupos["ajuste"]
    if not any(x is not None for x, _ in ajuste):
        raise ValueError("No hay transcripciones con confianza en el conjunto de ajuste.")
    # No convertir confirmaciones débiles en autorizaciones al calibrar.
    opciones = [(i/100, j/100) for i in range(30, 81, 5) for j in range(80, 101, 5) if i < j]
    def criterio(par):
        resultado = simular(ajuste, par)
        distancia = abs(par[0] - INICIALES[0]) + abs(par[1] - INICIALES[1])
        return resultado["coste"], resultado["errores_aceptados"], distancia
    propuesta = min(opciones, key=criterio)
    return [dict(grupo=g, opcion=nombre, **simular(datos, par))
            for g, datos in grupos.items()
            for nombre, par in (("inicial", INICIALES), ("propuesta", propuesta))]


def calcular(datos=DATOS, aplicar=False):
    detalle = datos / "corpus" / "detalle.csv"
    if not detalle.is_file():
        raise ValueError("Primero ejecuta principal.corpus_voz evaluar.")
    with detalle.open(encoding="utf-8-sig", newline="") as f:
        resultados = comparar(list(csv.DictReader(f)))
    salida = detalle.with_name("calibracion.csv")
    with salida.open("w", encoding="utf-8-sig", newline="") as dst:
        writer = csv.DictWriter(dst, fieldnames=list(resultados[0]))
        writer.writeheader()
        writer.writerows(resultados)
    if aplicar:
        base, nueva = resultados[-2:]
        if nueva["errores_aceptados"] > base["errores_aceptados"] or nueva["coste"] > base["coste"]:
            raise ValueError("La propuesta empeora en reserva. No se cambiaron los umbrales.")
        config = {k: nueva[k] for k in ("cmin", "cmax")}
        temp = datos / "umbrales.json.tmp"
        temp.write_text(json.dumps(config, indent=2), encoding="utf8")
        temp.replace(datos / "umbrales.json")
    return resultados


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aplicar", action="store_true", help="Guardar la propuesta revisada para el próximo inicio")
    args = parser.parse_args()
    try:
        for fila in calcular(aplicar=args.aplicar):
            print(fila)
        print("Umbrales configurados:", umbrales())
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
