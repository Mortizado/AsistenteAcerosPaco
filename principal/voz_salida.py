"""Salida de voz del Asistente Paco mediante Piper TTS."""

import re
import wave
from functools import lru_cache
from time import perf_counter
import winsound
from pathlib import Path

from piper import PiperVoice


# Localizar la carpeta principal del proyecto sin depender de dónde se ejecute.
RUTA_PROYECTO = Path(__file__).resolve().parent.parent
RUTA_VOCES = RUTA_PROYECTO / "data" / "voices"
RUTA_RESPUESTA = RUTA_PROYECTO / "data" / "respuesta_paco.wav"
NOMBRE_VOZ = "es_ES-davefx-medium"


@lru_cache(maxsize=1)
def _cargar_voz(modelo):
    return PiperVoice.load(modelo)


def precargar_voz():
    """Cargar Piper antes del primer turno y reutilizar el modelo en memoria."""
    modelo = RUTA_VOCES / f"{NOMBRE_VOZ}.onnx"
    if not modelo.is_file() or not modelo.with_suffix(".onnx.json").is_file():
        raise FileNotFoundError("No se encontró la voz de Paco en data/voices.")
    return _cargar_voz(modelo)


def hablar(texto):
    """Generar una respuesta con Piper y reproducirla en Windows."""
    if not texto or not texto.strip():
        print("Paco no tiene ninguna frase que decir.")
        return

    # Piper requiere el modelo de voz y su configuración JSON.
    modelo = RUTA_VOCES / f"{NOMBRE_VOZ}.onnx"
    configuracion = RUTA_VOCES / f"{NOMBRE_VOZ}.onnx.json"
    if not modelo.exists() or not configuracion.exists():
        print("No se encontró la voz de Paco en data/voices.")
        return

    try:
        inicio = perf_counter()
        voz = _cargar_voz(modelo)
        with wave.open(str(RUTA_RESPUESTA), "wb") as archivo:
            voz.synthesize_wav(texto.strip(), archivo)
        print(f"Tiempo de Piper: {(perf_counter() - inicio) * 1000:.1f} ms")
    except Exception as error:
        print("No se pudo sintetizar la voz:", error)
        return

    print("Paco:", texto.strip())
    try:
        # La reproducción termina antes de volver a abrir el micrófono.
        winsound.PlaySound(str(RUTA_RESPUESTA), winsound.SND_FILENAME)
    except RuntimeError as error:
        print("No se pudo reproducir el audio:", error)


def hablar_por_frases(texto, *, cancelado, primer_audio=None, sintetizado=None):
    """Emitir audio por frases y devolver solo las frases reproducidas completas."""
    import sounddevice as sd

    voz = precargar_voz()
    oidas = []
    for frase in re.split(r"(?<=[.!?])\s+", texto.strip()):
        if not frase or cancelado():
            break
        emitido = False
        for fragmento in voz.synthesize(frase):
            if cancelado():
                return oidas
            if sintetizado is not None:
                sintetizado()
                sintetizado = None
            audio = fragmento.audio_float_array
            frecuencia = fragmento.sample_rate
            paso = max(1, frecuencia // 50)
            with sd.OutputStream(
                channels=fragmento.sample_channels, samplerate=frecuencia,
                dtype="float32", blocksize=paso, latency="low",
            ) as salida:
                for inicio in range(0, len(audio), paso):
                    if cancelado():
                        salida.abort()
                        return oidas
                    salida.write(audio[inicio:inicio + paso].reshape(-1, fragmento.sample_channels))
                    emitido = True
                    if cancelado():
                        salida.abort()
                        return oidas
                    if primer_audio is not None:
                        primer_audio()
                        primer_audio = None
        if emitido and not cancelado():
            oidas.append(frase)
    return oidas


if __name__ == "__main__":
    frase = input("Escribe la frase que quieres que Paco diga: ").strip()
    hablar(frase)
