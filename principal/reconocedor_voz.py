"""Primer reconocimiento de voz de Asistente Paco con Silero y faster-whisper.

Ejecutar desde la raíz de AsistentePaco:
    py -m principal.reconocedor_voz

Esta primera versión lee un WAV; aún no escucha continuamente ni usa hilos.
"""

import math
import time
from pathlib import Path

from faster_whisper import WhisperModel
from silero_vad import get_speech_timestamps, load_silero_vad

from .emma import crear_emma
from .vad_silero import cargar_audio


# Palabras del taller que ayudan al reconocedor a entender el contexto.
VOCABULARIO = (
    "Aceros Paco, cizalla, plegadora, rodamiento, cuchilla, "
    "cilindro hidráulico, pieza, despiece, par de apriete, "
    "incidencia, desgaste, parte de trabajo."
)


def transcribir_audio(ruta_audio):
    """Detectar si hay voz, transcribirla y generar una interpretación EMMA."""
    ruta_audio = Path(ruta_audio)
    if not ruta_audio.is_file():
        raise FileNotFoundError(f"No se encontró el audio: {ruta_audio}")

    # Reutilizamos el lector de nuestro módulo Silero: WAV a 16 kHz, mono, 16 bits.
    audio, frecuencia = cargar_audio(ruta_audio)

    # VAD PREVIO obligatorio: no llamamos a Whisper si no hay voz detectada.
    print("Comprobando voz con Silero VAD...")
    modelo_vad = load_silero_vad()
    tramos = get_speech_timestamps(
        audio,
        modelo_vad,
        sampling_rate=frecuencia,
        threshold=0.5,
        min_speech_duration_ms=200,
        min_silence_duration_ms=150,
        return_seconds=True,
    )
    if not tramos:
        print("No se detectó voz. No se enviará nada a faster-whisper.")
        return None

    print(f"Silero detectó {len(tramos)} tramo(s) de posible voz.")

    # Primera prueba en CPU: INT8 consume menos memoria que modelos grandes.
    # La primera ejecución descarga el modelo 'base' si aún no está en caché.
    print("Cargando faster-whisper (modelo base)...")
    modelo = WhisperModel("base", device="cpu", compute_type="int8")

    inicio = time.perf_counter()
    segmentos, _ = modelo.transcribe(
        audio.numpy(),  # Muestras WAV ya decodificadas a 16 kHz.
        language="es",  # Idioma fijado para evitar detecciones erróneas.
        initial_prompt=VOCABULARIO,
        beam_size=5,
        vad_filter=True,  # Un segundo filtrado interno en el reconocedor.
        vad_parameters={"min_silence_duration_ms": 500},
        log_prob_threshold=-1.0,
        no_speech_threshold=0.6,
        condition_on_previous_text=False,
    )

    # El reconocedor devuelve un generador: hay que recorrerlo para transcribir.
    segmentos = list(segmentos)
    duracion_ms = (time.perf_counter() - inicio) * 1000
    texto = " ".join(s.text.strip() for s in segmentos).strip()

    if not texto:
        print("Se detectó voz, pero no se reconocieron palabras.")
        return None

    # Estimación INICIAL de confianza con la probabilidad logarítmica media.
    # No es una probabilidad calibrada: la ajustaremos con el corpus del Hito 2.
    probabilidades = [math.exp(s.avg_logprob) for s in segmentos]
    confianza = max(0.0, min(1.0, sum(probabilidades) / len(probabilidades)))

    emma = crear_emma(texto, "voz", confianza)
    print(f"Texto reconocido: {texto}")
    print(f"Confianza estimada: {confianza:.3f}")
    print(f"Tiempo de transcripción: {duracion_ms:.1f} ms")
    print("Interpretación EMMA:", emma)
    return emma


if __name__ == "__main__":
    raiz = Path(__file__).resolve().parent.parent
    transcribir_audio(raiz / "data" / "audio_prueba.wav")
