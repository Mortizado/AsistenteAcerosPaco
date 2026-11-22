"""Salida de voz del Asistente Paco mediante Piper TTS."""

import subprocess
import sys
import winsound
from pathlib import Path


# Localizar la carpeta principal del proyecto sin depender de dónde se ejecute.
RUTA_PROYECTO = Path(__file__).resolve().parent.parent
RUTA_VOCES = RUTA_PROYECTO / "data" / "voices"
RUTA_RESPUESTA = RUTA_PROYECTO / "data" / "respuesta_paco.wav"
NOMBRE_VOZ = "es_ES-davefx-medium"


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

    # sys.executable usa el mismo Python del entorno virtual .venv312.
    # La lista de argumentos evita problemas de comillas y espacios.
    comando = [
        sys.executable,
        "-m", "piper",
        "-m", NOMBRE_VOZ,
        "--data-dir", str(RUTA_VOCES),
        "-f", str(RUTA_RESPUESTA),
        "--", texto.strip(),
    ]

    try:
        # Crear el archivo WAV que contiene la respuesta hablada.
        subprocess.run(comando, check=True)
        print("Paco:", texto.strip())

        # Reproducir el WAV con los altavoces del ordenador (Windows).
        # Por ahora es una reproducción bloqueante: más adelante
        # implementaremos la interrupción de voz (barge-in).
        winsound.PlaySound(str(RUTA_RESPUESTA), winsound.SND_FILENAME)
    except subprocess.CalledProcessError as error:
        print("No se pudo sintetizar la voz:", error)
    except RuntimeError as error:
        print("No se pudo reproducir el audio:", error)


if __name__ == "__main__":
    frase = input("Escribe la frase que quieres que Paco diga: ").strip()
    hablar(frase)
