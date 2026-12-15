
import wave
from collections import deque
from contextlib import nullcontext
from functools import lru_cache
from time import perf_counter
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


FRECUENCIA = 16000
MUESTRAS_BLOQUE = 512  # Silero espera 32 ms a 16 kHz.
BLOQUES_PREVIOS = 8
BLOQUES_FIN = 13  # Aproximadamente 416 ms de silencio.
BLOQUES_MIN_VOZ = 5
BLOQUES_MAX_FRASE = 625  # Tope de 20 s si nunca hay una pausa.


@lru_cache(maxsize=1)
def _modelo_silero():
    from silero_vad import load_silero_vad

    return load_silero_vad()


def escuchar_frase(segundos_espera=None, *, cancelado=None, vad="silero", tiempos=None, al_detectar=None, fuente=None, detector=None, al_abrir=None):
    """Devolver PCM normalizado de una frase, o None si no empieza a tiempo."""
    if vad == "silero":
        from torch import from_numpy

        modelo = _modelo_silero()
        modelo.reset_states()
    elif vad == "energia":
        modelo = None
    else:
        raise ValueError(f"VAD no reconocido: {vad}")

    muestras_ruido = deque(maxlen=32)
    previos = deque(maxlen=BLOQUES_PREVIOS)
    frase = []
    bloques_voz = silencio = 0
    ultima_voz = None
    activacion = None
    ignorar = False

    # La evaluación inyecta bloques PCM en la misma ruta que el micrófono.
    entrada = nullcontext(fuente) if fuente is not None else sd.InputStream(
        samplerate=FRECUENCIA, channels=1, dtype="int16",
        blocksize=MUESTRAS_BLOQUE,
    )
    with entrada as microfono:
        if al_abrir is not None:
            al_abrir()
        inicio = perf_counter()
        while cancelado is None or not cancelado():
            if not frase and segundos_espera is not None:
                if perf_counter() - inicio >= segundos_espera:
                    return None

            datos, desbordado = microfono.read(MUESTRAS_BLOQUE)
            if datos is None:  # Fin del archivo de evaluación.
                return None
            if desbordado:
                if al_detectar is not None and bloques_voz >= BLOQUES_MIN_VOZ:
                    return None  # No mezclar dos órdenes tras perder muestras.
                if modelo is not None:
                    modelo.reset_states()
                activacion = None
                ignorar = False
                muestras_ruido.clear()
                previos.clear()
                frase = []
                bloques_voz = silencio = 0
                continue

            bloque = datos[:, 0].astype(np.float32) / 32768.0
            if modelo is not None:
                probabilidad = modelo(from_numpy(bloque), FRECUENCIA).item()
            else:
                rms = float(np.sqrt(np.mean(bloque ** 2)))
                if len(muestras_ruido) < 8:
                    muestras_ruido.append(rms)
                    continue
                umbral = max(0.004, float(np.median(muestras_ruido)) * 3)
                probabilidad = float(rms > umbral)
                if not frase and not probabilidad:
                    muestras_ruido.append(rms)
            if ignorar:
                # Descartar el resto de una conversación sin saludo.
                silencio = silencio + 1 if probabilidad < 0.35 else 0
                if silencio >= BLOQUES_FIN:
                    ignorar = False
                    silencio = 0
                continue
            if not frase:
                if probabilidad >= 0.50:
                    frase = [*previos, bloque]
                    bloques_voz = 1
                    if fuente is not None and tiempos is not None:
                        tiempos["inicio_muestra"] = fuente.posicion - MUESTRAS_BLOQUE
                    ultima_voz = perf_counter()
                else:
                    previos.append(bloque)
                continue

            frase.append(bloque)
            if probabilidad >= 0.50:
                bloques_voz += 1
                if bloques_voz == BLOQUES_MIN_VOZ and al_detectar is not None:
                    al_detectar()
                ultima_voz = perf_counter()
                silencio = 0
            elif probabilidad < 0.35 or silencio:
                silencio += 1

            fin = silencio >= BLOQUES_FIN or len(frase) >= BLOQUES_MAX_FRASE
            if detector is not None and activacion is None and bloques_voz >= BLOQUES_MIN_VOZ:
                if fin or len(frase) * MUESTRAS_BLOQUE >= int(2.6 * FRECUENCIA):
                    prefijo = np.concatenate(frase)
                    hallazgo = detector.detectar(prefijo)
                    if hallazgo is None:
                        ignorar = not fin
                        frase = []
                        previos.clear()
                        bloques_voz = silencio = 0
                        del prefijo
                        continue
                    saludo, resto, distancia = hallazgo
                    activacion = (saludo, len(prefijo) - len(resto), distancia)
            if fin:
                if bloques_voz >= BLOQUES_MIN_VOZ:
                    if activacion is not None and tiempos is not None:
                        tiempos["activacion"] = activacion
                    if tiempos is not None:
                        tiempos["fin_habla"] = ultima_voz
                        if fuente is not None:
                            tiempos["fin_muestra"] = fuente.posicion - silencio * MUESTRAS_BLOQUE
                    return np.concatenate(frase)
                previos.clear()
                frase = []
                bloques_voz = silencio = 0


if __name__ == "__main__":
    grabar_audio()
