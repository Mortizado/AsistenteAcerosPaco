"""Primer reconocimiento de voz de Asistente Paco con Silero y faster-whisper.

Ejecutar desde la raíz de AsistentePaco:
    py -m principal.reconocedor_voz

Esta primera versión lee un WAV; aún no escucha continuamente ni usa hilos.
"""

from functools import lru_cache
import math
import time
from pathlib import Path

from faster_whisper import WhisperModel
from silero_vad import get_speech_timestamps, load_silero_vad

from .catalogo import list_machines, vocabulario_taller
from .emma import crear_emma
from .vad_silero import cargar_audio


# Palabras del taller que ayudan al reconocedor a entender el contexto.
IDIOMA = "es"
ANCHO_BUSQUEDA = 1  # Comparar con 5 mediante principal.comparar_whisper.
NOMBRES_TALLER = vocabulario_taller(list_machines())
VOCABULARIO = (
    f"Hola Paco, Aceros Paco, {NOMBRES_TALLER}, pieza, despiece, par de apriete, "
    "referencia, repuestos, incidencia, desgaste, parte de trabajo."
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

    return transcribir_frase(audio.numpy(), filtrar_silencio=True)


@lru_cache(maxsize=1)
def precargar_reconocedor():
    """Mantener una instancia de Whisper para todos los turnos."""
    print("Cargando faster-whisper (modelo base)...")
    # Reutilizar la caché local incluso cuando el equipo está desconectado.
    import os
    cache = Path(os.environ.get("HF_HUB_CACHE", Path(os.environ.get("HF_HOME", Path.home()/".cache"/"huggingface"))/"hub"))
    repo = cache / "models--Systran--faster-whisper-base"
    referencia = repo / "refs" / "main"
    if referencia.is_file():
        carpeta = repo / "snapshots" / referencia.read_text(encoding="utf8").strip()
        if all((carpeta / f).is_file() for f in ("model.bin", "config.json", "tokenizer.json")):
            return WhisperModel(str(carpeta), device="cpu", compute_type="int8")
    return WhisperModel("base", device="cpu", compute_type="int8")


def transcribir_frase(muestras, *, filtrar_silencio=False, beam_size=ANCHO_BUSQUEDA):
    """Convertir una frase mono a 16 kHz en una interpretación EMMA."""
    # Primera prueba en CPU: INT8 consume menos memoria que modelos grandes.
    # La primera ejecución descarga el modelo 'base' si aún no está en caché.
    modelo = precargar_reconocedor()

    inicio = time.perf_counter()
    segmentos, _ = modelo.transcribe(
        muestras,
        language=IDIOMA,  # Idioma fijado, incluso para frases muy cortas.
        initial_prompt=VOCABULARIO,
        hotwords=f"Paco, {NOMBRES_TALLER}, despiece",
        beam_size=beam_size,
        vad_filter=filtrar_silencio,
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
