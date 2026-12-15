"""Grabación guiada y evaluación de voz de Paco, sin ejecutar las órdenes."""
import argparse
import csv
from pathlib import Path
import re
import unicodedata
import wave

import numpy as np

from .audio_capture import FRECUENCIA, escuchar_frase
from .catalogo import list_machines
from .comparar_vad import FuenteWav, leer

RAIZ = Path(__file__).resolve().parents[1] / "data" / "corpus"
CONDICIONES = ("silencio", "ruido")
FRASES = {
    "P1": (
        "Hola Paco",
        "Quiero consultar la cizalla",
        "¿Qué piezas tiene la plegadora?",
        "Dime la referencia del rodamiento de la cizalla",
        "¿Cuántas cuchillas quedan en el almacén?",
        "¿Qué par de apriete tiene el cilindro hidráulico de la plegadora?",
        "¿Hay repuestos de la guía lateral?",
        "Enséñame el despiece de la cizalla",
        "Amplía la imagen",
        "Siguiente página",
        "Registra una incidencia en la cizalla por cuchilla desgastada",
        "Registra el parte de cambio del rodamiento en la cizalla, cuarenta minutos",
        "Anota en el parte dos filtros para la plegadora",
        "No, esa no",
        "Sí, confirmo",
        "¿Y la referencia de la polea?",
        "Gracias Paco",
    ),
    "P2": (
        "Oye Paco",
        "Quiero consultar la plegadora",
        "¿Qué componentes tiene la cizalla?",
        "Dime el código de la matriz de la plegadora",
        "¿Quedan punzones de repuesto?",
        "¿Cuál es el par de apriete del tope trasero de la cizalla?",
        "¿Hay existencias de la correa?",
        "Muéstrame el despiece de la plegadora",
        "Reduce la imagen",
        "Página anterior",
        "Registra una incidencia en la plegadora por válvula dañada",
        "Registra el parte de cambio de la bomba hidráulica, treinta minutos",
        "Anota en el parte tres correas para la cizalla",
        "No, me refería a la matriz",
        "Confirmo",
        "¿Qué referencia tiene el pedal?",
        "Hasta luego Paco",
    ),
    "P3": (
        "Ayúdame Paco",
        "Vamos a ver la cizalla",
        "¿Qué piezas lleva la plegadora?",
        "¿Cuál es la referencia del sensor de posición de la plegadora?",
        "¿Cuántos ejes quedan?",
        "Dime el par de apriete de la mordaza de la plegadora",
        "¿Quedan repuestos del pisador?",
        "Quiero ver el despiece de la cizalla",
        "Amplía el plano",
        "Pasa a la siguiente página",
        "Registra una incidencia en la cizalla por soporte dañado",
        "Registra el parte de revisión de la cubierta, veinte minutos",
        "Anota en el parte cuatro válvulas para la plegadora",
        "Cancela la operación",
        "Sí, por favor",
        "Dime el código de la regla de medición",
        "Adiós Paco",
    ),
}

NUMEROS = dict(zip("uno dos tres cuatro cinco seis siete ocho nueve diez veinte treinta cuarenta".split(),
                   "1 2 3 4 5 6 7 8 9 10 20 30 40".split()))


def palabras(texto):
    texto = unicodedata.normalize("NFC", texto.casefold()).translate(
        str.maketrans("áéíóúü", "aeiouu"))
    return [NUMEROS.get(p, p) for p in re.findall(r"[a-zñ]+|[0-9]+", texto)]


def errores(ref, hip):
    """Distancia de edición en palabras con inserciones, borrados y sustituciones."""
    anterior = list(range(len(hip) + 1))
    for i, a in enumerate(ref, 1):
        fila = [i]
        for j, b in enumerate(hip, 1):
            fila.append(min(anterior[j] + 1, fila[-1] + 1, anterior[j-1] + (a != b)))
        anterior = fila
    return anterior[-1]


def entidades(tokens, catalogo):
    frase = " " + " ".join(tokens) + " "
    def aparece(nombre):
        return " " + " ".join(palabras(nombre)) + " " in frase
    maquinas = catalogo["maquinas"]
    return {
        "maquina": sorted(m["nombre"] for m in maquinas if aparece(m["nombre"])),
        "pieza": sorted(p["nombre"] for m in maquinas for p in m["piezas"]
                        if aparece(p["nombre"]) or aparece(p.get("plural", p["nombre"]))),
        "cantidad": [p for p in tokens if p.isdigit()],
    }


def puntuar(referencia, texto, catalogo):
    ref, hip = palabras(referencia), palabras(texto)
    objetivo, detectado = entidades(ref, catalogo), entidades(hip, catalogo)
    fila = {"palabras": len(ref), "errores": errores(ref, hip)}
    for campo, valores in objetivo.items():
        fila[campo] = " | ".join(valores)
        fila[campo + "_detectado"] = " | ".join(detectado[campo])
        fila["error_" + campo] = int(valores != detectado[campo]) if valores else None
    return fila


def muestras(raiz):
    for persona, frases in FRASES.items():
        for ambiente in CONDICIONES:
            for n, frase in enumerate(frases, 1):
                yield persona, ambiente, n, frase, raiz / persona / ambiente / f"{n:02d}.wav"


def escribir(ruta, filas):
    with ruta.open("w", encoding="utf-8-sig", newline="") as archivo:
        writer = csv.DictWriter(archivo, fieldnames=list(filas[0]))
        writer.writeheader()
        writer.writerows(filas)


def grabar(raiz, persona, ambiente):
    import sounddevice as sd
    print("Ambiente tranquilo." if ambiente == "silencio" else "Pon ruido de nave de fondo sin otras voces.")
    print("Lee la frase tal como aparece. Deja un segundo libre al principio y al final.")
    for quien, condicion, n, frase, ruta in muestras(raiz):
        if (quien, condicion) != (persona, ambiente) or ruta.exists():
            continue
        ruta.parent.mkdir(parents=True, exist_ok=True)
        while True:
            print(f"\n{persona} · {ambiente} · {n}/17 — {frase}")
            if input("Enter para grabar o s para salir: ").strip().lower() == "s":
                return
            segundos = 9 if len(frase.split()) > 8 else 6
            audio = sd.rec(segundos * FRECUENCIA, samplerate=FRECUENCIA, channels=1, dtype="int16")
            print(f"GRABANDO · {segundos} segundos", flush=True)
            sd.wait()
            pico = int(np.max(np.abs(audio.astype(np.int32))))
            if not pico:
                print("No se recibió audio. Comprueba el micrófono.")
                continue
            if pico >= 32767:
                print("Posible saturación. Conviene repetir la toma.")
            while True:
                opcion = input("Enter guarda · e escucha · r repite · s sale sin guardar: ").strip().lower()
                if opcion == "e":
                    sd.play(audio, FRECUENCIA)
                    sd.wait()
                elif opcion in ("", "r", "s"):
                    break
            if opcion == "s":
                return
            if opcion == "r":
                continue
            temporal = ruta.with_suffix(".tmp")
            with wave.open(str(temporal), "wb") as wav:
                wav.setparams((1, 2, FRECUENCIA, 0, "NONE", ""))
                wav.writeframes(audio.astype("<i2").tobytes())
            temporal.rename(ruta)
            break


def reconocer(pcm, transcribir):
    fuente = FuenteWav(pcm)
    textos, confianzas = [], []
    while fuente.posicion < len(pcm):
        audio = escuchar_frase(vad="silero", fuente=fuente)
        if audio is None:
            break
        emma = transcribir(audio)
        if emma:
            dato = emma["interpretation"]
            textos.append(dato["text"])
            confianzas.append(dato["confidence"])
    return " ".join(textos), min(confianzas, default=None)


def evaluar(raiz):
    from .reconocedor_voz import transcribir_frase
    catalogo = list_machines()
    filas = []
    for persona, ambiente, n, frase, ruta in muestras(raiz):
        if not ruta.exists():
            continue
        texto, confianza = reconocer(leer(ruta), transcribir_frase)
        filas.append(dict(persona=persona, ambiente=ambiente, numero=n, referencia=frase,
                          reconocido=texto, confianza=confianza, **puntuar(frase, texto, catalogo)))
    if not filas:
        print("No hay tomas guardadas.")
        return
    # Una evaluación nueva invalida la comparación de umbrales anterior.
    anterior = raiz / "calibracion.csv"
    if anterior.exists():
        from datetime import datetime
        anterior.rename(raiz / datetime.now().strftime("calibracion_%Y%m%d_%H%M%S_%f.csv"))
    escribir(raiz / "detalle.csv", filas)
    resumen = []
    for ambiente in CONDICIONES:
        grupo = [f for f in filas if f["ambiente"] == ambiente]
        if not grupo:
            continue
        total = sum(f["palabras"] for f in grupo)
        fallos = sum(f["errores"] for f in grupo)
        fila = dict(ambiente=ambiente, tomas=len(grupo), palabras=total, errores=fallos,
                    wer_porcentaje=round(100 * fallos / total, 2))
        for campo in ("maquina", "pieza", "cantidad"):
            valores = [f["error_" + campo] for f in grupo if f["error_" + campo] is not None]
            fila["casos_" + campo] = len(valores)
            fila["errores_" + campo] = sum(valores)
            fila["porcentaje_" + campo] = round(100 * sum(valores) / len(valores), 2) if valores else None
        resumen.append(fila)
        print(f"{ambiente}: {len(grupo)}/51 tomas · WER {fila['wer_porcentaje']} %")
    escribir(raiz / "resumen.csv", resumen)
    if len(filas) < 102:
        print("Resultados parciales. Completa las parejas pendientes antes de comparar.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("accion", choices=("estado", "grabar", "evaluar"))
    parser.add_argument("--persona", choices=FRASES)
    parser.add_argument("--ambiente", choices=CONDICIONES)
    args = parser.parse_args()
    if args.accion == "grabar" and not (args.persona and args.ambiente):
        parser.error("Indica --persona y --ambiente")
    RAIZ.mkdir(parents=True, exist_ok=True)
    if args.accion == "grabar":
        grabar(RAIZ, args.persona, args.ambiente)
    filas = [dict(persona=p, ambiente=c, numero=n, referencia=f,
                  archivo=r.relative_to(RAIZ).as_posix(), grabada=int(r.exists()))
             for p,c,n,f,r in muestras(RAIZ)]
    escribir(RAIZ / "guion.csv", filas)
    for persona in FRASES:
        print(persona, *(f"{c}: {sum(f['grabada'] for f in filas if f['persona']==persona and f['ambiente']==c)}/17"
                         for c in CONDICIONES))
    print("Carpeta:", RAIZ)
    if args.accion == "evaluar":
        evaluar(RAIZ)


if __name__ == "__main__":
    main()
