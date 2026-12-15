
"""Asistente Paco: múltiples consultas por voz."""

from .audio_capture import escuchar_frase
from .reconocedor_voz import transcribir_frase
from .llm import main as consultar_llm
from .voz_salida import hablar


def procesar_consulta():
    """Escuchar una orden, reconocerla y responder hablando."""

    # 1. Grabar una consulta desde el micrófono.
    print("Habla ahora.")
    frase = escuchar_frase(segundos_espera=8)

    # 2. Utilizar Silero y faster-whisper para reconocer la voz.
    emma = transcribir_frase(frase) if frase is not None else None

    if emma is None:
        hablar("No he detectado una orden clara. Inténtalo de nuevo.")
        return

    # 3. Extraer el texto y la confianza de la interpretación EMMA.
    interpretacion = emma.get("interpretation", {})
    pregunta = interpretacion.get("text", "").strip()
    confianza = interpretacion.get("confidence", 0.0)

    if not pregunta:
        hablar("No he podido entender lo que dijiste.")
        return

    # Rechazar interpretaciones de confianza demasiado baja.
    # Más adelante, InteractionManager controlará las confirmaciones.
    if confianza < 0.50:
        hablar("No he entendido bien. ¿Puedes repetirlo?")
        return

    print("Consulta reconocida:", pregunta)

    # 4. Qwen consulta las herramientas del taller.
    # llm.py también envía la respuesta a Piper.
    consultar_llm(pregunta)


def main():
    """Mantener el asistente disponible para varias consultas."""

    print("=== ASISTENTE PACO ===")
    print("Puedes hacer varias consultas sin cerrar el programa.")
    print("Escribe 'salir' para terminar.")

    # El ciclo mantiene la aplicación disponible.
    while True:
        opcion = input(
            "\nPresiona Enter para hablar o escribe 'salir': "
        ).strip().lower()

        # Finalizar el asistente cuando el usuario lo solicite.
        if opcion == "salir":
            print("Asistente Paco finalizado.")
            break

        # Procesar una nueva orden de voz.
        procesar_consulta()


if __name__ == "__main__":
    main()
