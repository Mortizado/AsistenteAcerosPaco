
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd


# Grabar audio desde el micrófono en formato PCM de 16 bits.
def grabar_audio(segundos=5):
    frecuencia = 16000
    canales = 1

    # Guardar el archivo dentro de la carpeta data del proyecto.
    ruta_proyecto = Path(__file__).resolve().parent.parent
    ruta_audio = ruta_proyecto / "data" / "audio_prueba.wav"
    ruta_audio.parent.mkdir(parents=True, exist_ok=True)

    print(f"Grabando durante {segundos} segundos. ¡Habla ahora!")

    # sd.rec captura el audio; sd.wait espera a que termine.
    audio = sd.rec(
        int(segundos * frecuencia),
        samplerate=frecuencia,
        channels=canales,
        dtype="int16"
    )
    sd.wait()

    # Guardar como WAV mono, a 16 kHz y 16 bits por muestra.
    with wave.open(str(ruta_audio), "wb") as archivo:
        archivo.setnchannels(canales)
        archivo.setsampwidth(2)
        archivo.setframerate(frecuencia)
        archivo.writeframes(audio.tobytes())

    # Comprobar que se capturó una señal distinta del silencio digital.
    pico = int(np.max(np.abs(audio.astype(np.int32))))
    print("Grabación guardada en:", ruta_audio)
    print("Pico de amplitud:", pico)

    if pico == 0:
        print("Advertencia: no se detectó señal. Revisa el micrófono.")

    return ruta_audio


if __name__ == "__main__":
    grabar_audio()
