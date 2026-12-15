"""Evaluación del VAD usado en la interfaz, con WAV o grabación guiada."""
import argparse
import csv
from datetime import datetime
from pathlib import Path
from statistics import median
from time import perf_counter
import wave

import numpy as np
from .audio_capture import BLOQUES_FIN, FRECUENCIA, MUESTRAS_BLOQUE, escuchar_frase

TIPOS = ("silencio", "voz", "ruido", "voz_ruido")
FRASES = ("Hola Paco", "Consulta las piezas de la cizalla", "¿Cuántas cuchillas quedan?")
RAIZ = Path(__file__).resolve().parents[1] / "data" / "evaluacion_vad"


def leer(ruta):
    with wave.open(str(ruta), "rb") as wav:
        if wav.getparams()[:3] != (1, 2, FRECUENCIA) or not wav.getnframes():
            raise ValueError(f"{ruta}: usa WAV mono PCM de 16 bits a 16 kHz con audio")
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")


class FuenteWav:
    """Entregar bloques consecutivos y cerrar una frase que alcance el borde."""
    def __init__(self, pcm):
        self.posicion = 0
        cola = (-len(pcm)) % MUESTRAS_BLOQUE + BLOQUES_FIN * MUESTRAS_BLOQUE
        self.datos = np.pad(pcm, (0, cola)).reshape(-1, 1)

    def read(self, cantidad):
        if self.posicion >= len(self.datos):
            return None, False
        self.posicion += cantidad
        return self.datos[self.posicion - cantidad:self.posicion], False


def detectar(pcm, vad):
    fuente = FuenteWav(pcm)
    tramos = []
    while fuente.posicion < len(pcm):
        marcas = {}
        frase = escuchar_frase(vad=vad, fuente=fuente, tiempos=marcas)
        if frase is None:
            break
        tramos.append(tuple(n / FRECUENCIA for n in (
            marcas["inicio_muestra"], marcas["fin_muestra"], fuente.posicion)))
    return tramos


def evaluar(pcm, vad, tipo, inicio=None, fin=None):
    """Una frase por archivo positivo. El tiempo de cómputo excluye carga y disco."""
    duracion = len(pcm) / FRECUENCIA
    negativo = tipo in ("silencio", "ruido")
    anotado = inicio is not None or fin is not None
    if anotado and (negativo or inicio is None or fin is None or not 0 <= inicio < fin <= duracion):
        raise ValueError("Indica inicio y fin en segundos dentro de un archivo con voz")
    detectar(pcm, vad)
    tiempos = []
    for _ in range(3):
        t = perf_counter()
        tramos = detectar(pcm, vad)
        tiempos.append(1000 * (perf_counter() - t))
    fila = dict(tipo=tipo, vad=vad, segundos=round(duracion, 4), tramos=len(tramos),
                computo_ms=round(median(tiempos), 2), falsos_positivos=None,
                omision=None, retraso_fin_ms=None, cierre_interno_ms=None,
                cierre_fuera_wav=None, intervalos_s=str([(round(a, 3), round(b, 3)) for a,b,_ in tramos]))
    if negativo:
        fila["falsos_positivos"] = len(tramos)
    elif anotado:
        solapes = [t for t in tramos if t[0] < fin and t[1] > inicio]
        fila["falsos_positivos"] = len(tramos) - len(solapes)
        fila["omision"] = int(not solapes)
        if solapes and solapes[0][2] <= duracion:
            fila["retraso_fin_ms"] = round(1000 * (solapes[0][2] - fin), 1)
    if tramos:
        fila["cierre_interno_ms"] = round(median((c-b)*1000 for _,b,c in tramos), 1)
        fila["cierre_fuera_wav"] = int(any(c > duracion for _,_,c in tramos))
    return fila


def grabar(carpeta):
    import sounddevice as sd
    carpeta.mkdir(parents=True, exist_ok=False)
    with (carpeta / "muestras.csv").open("w", newline="", encoding="utf8") as f:
        salida = csv.writer(f)
        salida.writerow(["archivo", "tipo", "inicio_s", "fin_s"])
        for tipo in TIPOS:
            ruido = tipo in ("ruido", "voz_ruido")
            print("Pon ruido de nave sin voces." if ruido else "Busca un ambiente tranquilo.")
            for i, frase in enumerate(FRASES, 1):
                nombre = f"{tipo}_{i}.wav"
                orden = "Permanece en silencio." if tipo in ("silencio", "ruido") else f"Di una vez «{frase}»."
                input(f"{nombre} · {orden} Pulsa Enter y espera a ver GRABANDO. ")
                audio = sd.rec(7 * FRECUENCIA, samplerate=FRECUENCIA, channels=1, dtype="int16")
                print("GRABANDO · 7 segundos. Deja un segundo libre al inicio y al final.", flush=True)
                sd.wait()
                with wave.open(str(carpeta / nombre), "wb") as wav:
                    wav.setparams((1, 2, FRECUENCIA, 0, "NONE", ""))
                    wav.writeframes(audio.astype("<i2").tobytes())
                salida.writerow([nombre, tipo, "", ""])
                f.flush()
    return carpeta / "muestras.csv"


def dibujar(pcm, destino):
    """Mostrar la señal sin superponer decisiones de ningún detector."""
    from xml.sax.saxutils import escape

    ancho = 1400
    duracion = len(pcm) / FRECUENCIA
    escala = 125 / max(1, int(np.max(np.abs(pcm.astype(np.int32)))))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1500 380">',
           '<rect width="1500" height="380" fill="white"/>',
           '<g font-family="Arial" font-size="16" fill="#164459">',
           f'<text x="50" y="32">{escape(destino.stem)} · Tiempo en segundos · Amplitud relativa al pico</text>']
    for i in range(int(duracion * 10) + 1):
        x = 50 + ancho * i / (10 * duracion)
        color = "#9ab2bc" if i % 5 == 0 else "#e3ebef"
        svg.append(f'<path stroke="{color}" d="M{x:.2f} 55V320"/>')
        if i % 5 == 0:
            svg.append(f'<text x="{x:.2f}" y="345" text-anchor="middle">{i/10:.1f}</text>')
    for x, bloque in enumerate(np.array_split(pcm, ancho)):
        if bloque.size:
            svg.append(f'<path stroke="#116879" d="M{x+50} {185-bloque.max()*escala:.2f}V{185-bloque.min()*escala:.2f}"/>')
    svg.append('</g></svg>')
    destino.write_text("".join(svg), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modos = parser.add_mutually_exclusive_group(required=True)
    modos.add_argument("--grabar", action="store_true")
    modos.add_argument("--lote", type=Path)
    modos.add_argument("--tipo", choices=TIPOS)
    parser.add_argument("--archivo", type=Path, default=Path("data/audio_prueba.wav"))
    parser.add_argument("--inicio", type=float)
    parser.add_argument("--fin", type=float)
    args = parser.parse_args()
    carpeta = RAIZ / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    if args.grabar:
        args.lote = grabar(carpeta)
    if args.lote:
        print("Muestras:", args.lote)
        with args.lote.open(encoding="utf-8-sig", newline="") as f:
            muestras = [(args.lote.parent / r["archivo"], r["tipo"],
                         float(r["inicio_s"]) if r["inicio_s"] else None,
                         float(r["fin_s"]) if r["fin_s"] else None) for r in csv.DictReader(f)]
    else:
        muestras = [(args.archivo, args.tipo, args.inicio, args.fin)]
    if not muestras:
        parser.error("El lote no tiene muestras")
    carpeta.mkdir(parents=True, exist_ok=True)
    filas = []
    for ruta, tipo, inicio, fin in muestras:
        if tipo not in TIPOS:
            parser.error(f"Tipo incorrecto: {tipo}")
        pcm = leer(ruta)
        if tipo in ("voz", "voz_ruido") and inicio is None and args.lote:
            dibujar(pcm, carpeta / (ruta.stem + ".svg"))
        for vad in ("energia", "silero"):
            fila = evaluar(pcm, vad, tipo, inicio, fin)
            filas.append({"archivo": ruta.name, **fila})
            print(f"{ruta.name} · {vad}: {fila['tramos']} tramos, {fila['computo_ms']} ms de cálculo")
    destino = carpeta / "resultados.csv"
    with destino.open("w", newline="", encoding="utf8") as f:
        escritor = csv.DictWriter(f, fieldnames=list(filas[0]))
        escritor.writeheader()
        escritor.writerows(filas)
    for vad in ("energia", "silero"):
        for tipo in TIPOS:
            grupo = [r for r in filas if r["vad"] == vad and r["tipo"] == tipo]
            if not grupo:
                continue
            if tipo in ("silencio", "ruido"):
                fp = sum(r["falsos_positivos"] for r in grupo)
                print(f"{vad} · {tipo}: {fp} falsas activaciones en {sum(r['segundos'] for r in grupo):.1f} s")
            else:
                valores = [r["retraso_fin_ms"] for r in grupo if r["retraso_fin_ms"] is not None]
                print(f"{vad} · {tipo}: {sum(r['tramos'] > 0 for r in grupo)}/{len(grupo)} archivos con detecciones")
                if valores:
                    print(f"Mediana de retraso final: {median(valores):.1f} ms, n={len(valores)}")
                else:
                    print("Sin retraso medible. Revisa las anotaciones y el silencio final.")
    print("Resultados:", destino)


if __name__ == "__main__":
    main()
