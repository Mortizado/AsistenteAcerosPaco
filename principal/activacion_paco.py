"""Activación y conversación por voz: «Hola, Paco».

Ejecutar desde la raíz del proyecto:
    python -m principal.activacion_paco

Escucha bloques de 5 segundos para reconocer la frase de activación.
Una vez activado, atiende varias consultas de 8 segundos hasta que el usuario
se despide. Todavía no es escucha simultánea ni un detector instantáneo.
"""

import re
import unicodedata
import wave
from pathlib import Path

import sounddevice as sd

from .audio_capture import grabar_audio
from .reconocedor_voz import transcribir_audio
from .llm import main as consultar_llm
from .voz_salida import hablar


# Mantenemos la frecuencia y los 16 bits exigidos en la práctica.
FRECUENCIA = 16000
DURACION = 5
RUTA_PROYECTO = Path(__file__).resolve().parent.parent
RUTA_AUDIO = RUTA_PROYECTO / "data" / "activacion_prueba.wav"

# Estas frases cierran la conversación actual y devuelven a Paco al modo de espera.
FRASES_DESPEDIDA = {
    "adios", "adios paco", "hasta luego", "hasta luego paco",
    "salir", "terminar", "paco descansa", "gracias paco",
}


def grabar_bloque():
    """Grabar 5 segundos sin sobrescribir audio_prueba.wav."""
    RUTA_AUDIO.parent.mkdir(parents=True, exist_ok=True)

    audio = sd.rec(
        int(FRECUENCIA * DURACION),
        samplerate=FRECUENCIA,
        channels=1,
        dtype="int16",
    )
    sd.wait()

    with wave.open(str(RUTA_AUDIO), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)  # 2 bytes = 16 bits por muestra.
        archivo.setframerate(FRECUENCIA)
        archivo.writeframes(audio.tobytes())

    return RUTA_AUDIO


def normalizar_texto(texto):
    """Unificar mayúsculas, tildes y signos para buscar la frase."""
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(letra for letra in texto if not unicodedata.combining(letra))
    return re.sub(r"[^a-z0-9\s]", " ", texto)


def contiene_activacion(texto):
    """Aceptar 'Hola Paco' u 'Oye Paco', incluso si hay comas."""
    texto = normalizar_texto(texto)
    return bool(re.search(r"\b(?:hola|oye)\s+paco\b", texto))


def es_despedida(texto):
    """Comprobar si el usuario quiere dejar de hacer consultas."""
    texto = " ".join(normalizar_texto(texto).split())
    return texto in FRASES_DESPEDIDA


def atender_conversacion():
    """Responder varias consultas después de una única activación."""
    fallos_consecutivos = 0

    while True:
        # Piper termina la reproducción antes de que grabemos de nuevo.
        # Esto reduce el riesgo de que Paco escuche su propia respuesta.
        print("Ahora di tu consulta. Tienes 8 segundos para hablar.")
        ruta_consulta = grabar_audio(8)
        emma_consulta = transcribir_audio(ruta_consulta)

        if emma_consulta is None:
            fallos_consecutivos += 1
            if fallos_consecutivos >= 2:
                hablar("No te escucho. Volveré a esperar mi nombre.")
                return
            hablar("No he detectado una consulta. ¿Puedes repetirla?")
            continue

        # EMMA mantiene el texto y la confianza del reconocedor.
        interpretacion_consulta = emma_consulta.get("interpretation", {})
        pregunta = interpretacion_consulta.get("text", "").strip()
        confianza_consulta = interpretacion_consulta.get("confidence", 0.0)

        if not pregunta or confianza_consulta < 0.50:
            fallos_consecutivos += 1
            if fallos_consecutivos >= 2:
                hablar("No logro entenderte. Volveré al modo de espera.")
                return
            hablar("No he entendido bien la consulta. Inténtalo de nuevo.")
            continue

        fallos_consecutivos = 0

        # Al despedirse, Paco deja de atender consultas pero sigue disponible.
        if es_despedida(pregunta):
            hablar("Hasta luego. Cuando me necesites, di hola Paco.")
            return

        print("Consulta enviada a Qwen:", pregunta)

        # Reutilizamos las herramientas existentes del catálogo.
        # Por ahora sólo se permiten consultas de lectura.
        # En tu llm.py, main(pregunta) también reproduce la respuesta con Piper.
        consultar_llm(pregunta)
        # NO cerramos el ciclo: volveremos a grabar una consulta nueva.


def main():
    print("=== ACTIVACIÓN POR VOZ DE ASISTENTE PACO ===")
    print("Di 'Hola, Paco' durante una de las grabaciones.")
    print("El programa analiza bloques de 5 segundos.")
    print("Después podrás realizar varias consultas seguidas.")
    print("Di 'Adiós, Paco' para regresar al modo de espera.")
    print("Para cerrar el programa, presiona Ctrl+C.\n")

    try:
        while True:
            print("Escuchando 5 segundos...")
            ruta_audio = grabar_bloque()

            # Nuestro reconocedor ya utiliza Silero VAD antes de Whisper.
            emma = transcribir_audio(ruta_audio)
            if emma is None:
                print("Sin voz detectada. Seguimos escuchando.\n")
                continue

            interpretacion = emma.get("interpretation", {})
            texto = interpretacion.get("text", "")
            confianza = interpretacion.get("confidence", 0.0)

            # La palabra clave por sí sola no confirma una acción del taller.
            if confianza >= 0.50 and contiene_activacion(texto):
                print("¡Frase de activación reconocida!")
                hablar("¡Hola! Soy Paco. Te escucho.")

                # Cuando Piper termina de hablar, grabamos la petición siguiente.
                # Así evitamos que el micrófono capture la propia voz de Paco.
                atender_conversacion()
                print("Paco volvió al modo de espera.\n")
                continue

            print("No se ha dicho 'Hola, Paco'. Seguimos escuchando.\n")

    except KeyboardInterrupt:
        print("\nActivación detenida por el usuario.")


if __name__ == "__main__":
    main()
