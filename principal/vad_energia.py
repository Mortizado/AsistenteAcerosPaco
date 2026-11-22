
import wave
from pathlib import Path

import numpy as np


# Detectar tramos de voz mediante la energía de la señal.
# Es un VAD sencillo: los ruidos fuertes también pueden parecer voz.
def detectar_voz(ruta_audio):

    # Leer el archivo WAV generado por audio_capture.py.
    with wave.open(str(ruta_audio), "rb") as archivo:
        frecuencia = archivo.getframerate()
        canales = archivo.getnchannels()
        bits = archivo.getsampwidth() * 8
        muestras = archivo.readframes(archivo.getnframes())

    # El prototipo trabaja con audio mono a 16 kHz y 16 bits.
    if frecuencia != 16000 or canales != 1 or bits != 16:
        raise ValueError("El audio debe ser mono, a 16000 Hz y 16 bits.")

    # Convertir las muestras enteras a números entre -1 y 1.
    audio = np.frombuffer(muestras, dtype=np.int16).astype(np.float32)
    audio = audio / 32768.0

    # Analizar el audio en ventanas de 30 milisegundos.
    duracion_ventana = 0.03
    muestras_ventana = int(frecuencia * duracion_ventana)
    total_ventanas = len(audio) // muestras_ventana

    if total_ventanas == 0:
        print("El audio es demasiado corto para analizarlo.")
        return []

    ventanas = audio[:total_ventanas * muestras_ventana].reshape(
        total_ventanas, muestras_ventana
    )

    # Calcular la energía RMS (volumen aproximado) por ventana.
    energias = np.sqrt(np.mean(ventanas ** 2, axis=1))

    # Calibración: durante los primeros 0,7 segundos debe haber silencio.
    ventanas_calibracion = min(total_ventanas, int(0.7 / duracion_ventana))
    energia_ruido = float(np.mean(energias[:ventanas_calibracion]))

    # Una ventana se considera voz si supera el nivel de ruido.
    # El valor 0.004 evita detectar fluctuaciones casi imperceptibles.
    umbral = max(0.004, energia_ruido * 3)
    hay_voz = energias > umbral

    # Unir interrupciones cortas dentro de una frase (hasta 0,21 s).
    hueco_maximo = int(0.21 / duracion_ventana)
    indices_voz = np.flatnonzero(hay_voz)

    if len(indices_voz) == 0:
        print("No se detectó voz con el umbral actual.")
        print(f"Energía de ruido: {energia_ruido:.5f} | Umbral: {umbral:.5f}")
        return []

    # Agrupar ventanas cercanas en intervalos continuos.
    intervalos = []
    inicio = anterior = int(indices_voz[0])

    for indice in indices_voz[1:]:
        indice = int(indice)
        if indice - anterior > hueco_maximo + 1:
            intervalos.append((inicio, anterior + 1))
            inicio = indice
        anterior = indice

    intervalos.append((inicio, anterior + 1))

    # Descartar sonidos aislados inferiores a 0,18 segundos.
    minimo_ventanas = int(0.18 / duracion_ventana)
    tramos_voz = [
        (round(inicio * duracion_ventana, 2),
         round(fin * duracion_ventana, 2))
        for inicio, fin in intervalos
        if fin - inicio >= minimo_ventanas
    ]

    print(f"Energía de ruido: {energia_ruido:.5f}")
    print(f"Umbral de detección: {umbral:.5f}")

    if not tramos_voz:
        print("No se detectaron tramos suficientemente largos de voz.")
    else:
        for numero, (inicio, fin) in enumerate(tramos_voz, start=1):
            print(f"Tramo {numero}: desde {inicio:.2f} s hasta {fin:.2f} s")

    return tramos_voz


if __name__ == "__main__":
    ruta_proyecto = Path(__file__).resolve().parent.parent
    ruta_audio = ruta_proyecto / "data" / "audio_prueba.wav"

    if not ruta_audio.exists():
        print("No se encontró data/audio_prueba.wav. Graba primero el audio.")
    else:
        detectar_voz(ruta_audio)
