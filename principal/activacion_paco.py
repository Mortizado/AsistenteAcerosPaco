"""Activación y conversación por voz de Asistente Paco.

Ejecutar desde la raíz del proyecto:
    python -m principal.activacion_paco

El detector acústico filtra el saludo antes de enviar la consulta a Whisper.
"""

import re
import unicodedata
from time import perf_counter

from .audio_capture import escuchar_frase
from .emma import evento_voz, crear_emma
from .wake_word import cargar_detector
from .calibracion import umbrales
from .reconocedor_voz import precargar_reconocedor, transcribir_frase


PATRON_ACTIVACION = re.compile(
    r"\b(?:(?:hola|hey|ey|oye)[\s,]+paco|paco[\s,]+ay[uú]dame|ay[uú]dame[\s,]+paco)\b",
    re.IGNORECASE,
)


# Estas frases cierran la conversación actual y devuelven a Paco al modo de espera.
FRASES_DESPEDIDA = {
    "listo", "listo paco", "gracias", "listo gracias", "listo gracias paco",
    "adios", "adios paco", "hasta luego", "hasta luego paco",
    "salir", "terminar", "paco descansa", "gracias paco",
}


def normalizar_texto(texto):
    """Unificar mayúsculas, tildes y signos para buscar la frase."""
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(letra for letra in texto if not unicodedata.combining(letra))
    return re.sub(r"[^a-z0-9\s]", " ", texto)


def contiene_activacion(texto):
    """Detectar las frases de activación en texto transcrito."""
    return PATRON_ACTIVACION.search(unicodedata.normalize("NFC", texto)) is not None


def es_despedida(texto):
    """Comprobar si el usuario quiere dejar de hacer consultas."""
    texto = " ".join(normalizar_texto(texto).split())
    return texto in FRASES_DESPEDIDA


def escuchar_conversacion(
    responder, *, cancelado=lambda: False,
    vad="silero", audio_recibido=None, recoger_interrupcion=None, estado=lambda texto: None,
):
    """Compartir la activación y la despedida entre consola e interfaz."""
    estado("Preparando el reconocimiento en español…")
    detector = cargar_detector()
    precargar_reconocedor()
    aviso = "Micrófono activo · Di «Hola Paco»."
    minimo, _ = umbrales()
    activo = False
    while not cancelado():
        tiempos = {}
        # Consumir una sola vez la orden capturada mientras hablaba Paco.
        pendiente = recoger_interrupcion() if recoger_interrupcion else None
        if pendiente is not None and activo:
            frase, tiempos = pendiente
        else:
            frase = escuchar_frase(
                segundos_espera=8 if activo else None, cancelado=cancelado, vad=vad,
                tiempos=tiempos, detector=None if activo else detector,
                al_abrir=None if activo else lambda: estado(aviso),
            )
        if cancelado():
            return
        fin_captura = tiempos.get("fin_captura", perf_counter())
        if not activo:
            if frase is None or "activacion" not in tiempos:
                continue
            saludo, corte, distancia = tiempos.pop("activacion")
            frase = frase[corte:]
            estado(f"Activado con «{saludo}». Te escucho.")
        # Whisper solo recibe la orden, nunca el audio descartado en espera.
        emma = None
        if frase is not None and len(frase):
            estado("Reconociendo lo que dijiste.")
            emma = transcribir_frase(frase)
        tiempos.update(fin_captura=fin_captura, fin_transcripcion=perf_counter())
        if cancelado():
            return
        if frase is not None and len(frase) and audio_recibido is not None:
            audio_recibido(frase)
        interpretacion = emma["interpretation"] if emma else {}
        texto = interpretacion.get("text", "")
        confianza = interpretacion.get("confidence", 0.0)

        if not activo:
            # La distancia acústica no es una confianza de transcripción.
            emma = evento_voz("activacion", emma or crear_emma("", "voz", 0.0))
            emma["interpretation"].update(saludo=saludo, distancia_acustica=distancia)
            if not texto:
                tiempos.pop("fin_habla", None)
        elif confianza >= minimo and es_despedida(texto):
            emma = evento_voz("despedida", emma)
        elif not texto.strip():
            emma = evento_voz("silencio" if frase is None else "sin_reconocimiento", emma)

        # El gestor decide si vuelve a esperar la palabra de activación.
        seguir = responder({**emma, "tiempos": tiempos})
        if seguir is not None:
            activo = seguir


def crear_consola(hablar):
    """Compartir el gestor de la interfaz sin depender de Qt."""
    from .events import EventBus
    from .interaction_manager import InteractionManager
    from .modality_component import ModalityComponent

    bus = EventBus()
    gestor = InteractionManager()
    gestor.conectar_bus(bus)
    voz = ModalityComponent("voz", bus)
    respuestas = []
    bus.suscribir("respuesta_voz", respuestas.append)

    def responder(emma):
        entrada = emma["interpretation"]
        voz.enviar_resultado({**emma, "interpretation": {**entrada, "puede_interpretar": True}})
        respuesta = respuestas.pop()
        if respuesta.get("interpretar"):
            try:
                from .interpretar_voz import interpretar
                propuesta = interpretar(entrada["text"], respuesta["contexto"],
                                        respuesta["catalogo"], lambda: False)
            except ImportError as error:
                print("Ollama no disponible:", error)
                propuesta = None
            nueva = {**entrada, "evento": "consulta", "puede_interpretar": False,
                     "propuesta": propuesta}
            voz.enviar_resultado({**emma, "interpretation": nueva})
            respuesta = respuestas.pop()
        hablar(respuesta["texto"])
        return respuesta["seguir"]

    return responder


def main():
    from .voz_salida import hablar
    print("Di «Hey Paco», «Hola Paco» o «Ayúdame, Paco». Usa «Adiós Paco» para volver a espera.")
    print("Para cerrar el programa, presiona Ctrl+C.")
    try:
        escuchar_conversacion(crear_consola(hablar), estado=print)
    except KeyboardInterrupt:
        print("\nActivación detenida por el usuario.")


if __name__ == "__main__":
    main()
