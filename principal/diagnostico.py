"""Inspección local de los requisitos del Hito 2. No graba ni modifica datos."""
import importlib
from importlib.metadata import version
from pathlib import Path
import sys

from .calibracion import umbrales


def comprobar(nombre, funcion):
    try:
        print(f"[OK] {nombre}: {funcion()}")
    except Exception as error:
        print(f"[REVISAR] {nombre}: {type(error).__name__} · {error}")


def dispositivos():
    import sounddevice as sd
    entrada = sd.query_devices(kind="input")
    salida = sd.query_devices(kind="output")
    sd.check_input_settings(channels=1, samplerate=16000, dtype="int16")
    return f"{entrada['name']} / {salida['name']}"


def servidor():
    from ollama import Client
    from .llm import MODELO
    cliente = Client(timeout=3)
    try:
        cliente.show(MODELO)
        return MODELO
    finally:
        cliente.close()


def voz():
    from .voz_salida import precargar_voz
    precargar_voz()
    return "modelo de Piper cargado"


def paquete(nombre):
    importlib.import_module(nombre.replace("-", "_"))
    return version(nombre)


def main():
    print(f"Python {sys.version.split()[0]} · {sys.executable}")
    print("Raíz del proyecto:", Path(__file__).resolve().parents[1])
    print("Umbrales configurados:", umbrales())
    for nombre in ("PySide6", "transitions", "numpy", "faster-whisper", "silero-vad", "librosa", "matplotlib"):
        comprobar(nombre, lambda: paquete(nombre))
    comprobar("Micrófono y altavoces", dispositivos)
    comprobar("Voz en español", voz)
    comprobar("Servidor y modelo Ollama", servidor)


if __name__ == "__main__":
    main()
