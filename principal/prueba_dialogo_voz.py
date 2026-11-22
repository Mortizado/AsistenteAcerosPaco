"""Prueba de integración de voz de Asistente Paco.

Conecta lo que ya tenemos: WAV -> Silero -> faster-whisper -> EMMA
-> consulta de catálogo -> Piper (respuesta hablada).

Es una prueba de integración, todavía SIN LLM ni escucha permanente.
"""

from pathlib import Path

from .catalogo import list_machines
from .reconocedor_voz import transcribir_audio
from .voz_salida import hablar


def preparar_respuesta(emma):
    """Preparar una respuesta de lectura basada en la transcripción."""
    texto = emma["interpretation"]["text"].casefold()

    # Reutilizamos el catálogo existente, sin duplicar datos de máquinas.
    maquinas = list_machines()["maquinas"]

    for maquina in maquinas:
        nombre = maquina["nombre"]

        # Prueba sencilla de palabras clave; después la sustituiremos por el LLM.
        if nombre.casefold() in texto:
            piezas = [
                pieza["nombre"]
                for pieza in maquina.get("piezas", [])
                if pieza.get("nombre")
            ]
            if piezas:
                nombres_piezas = ", ".join(piezas)
                return (
                    f"Encontré la máquina {nombre}. "
                    f"Sus piezas registradas son: {nombres_piezas}. "
                    "¿Qué información necesitas?"
                )

            return f"Encontré la máquina {nombre}, pero no tiene piezas registradas."

    # Si no se menciona ninguna máquina, Paco ofrece las disponibles.
    nombres = ", ".join(maquina["nombre"] for maquina in maquinas)
    return f"Tenemos disponibles estas máquinas: {nombres}. ¿Cuál deseas consultar?"


def main():
    # Usamos el mismo WAV con el que ya probamos el reconocimiento.
    raiz_proyecto = Path(__file__).resolve().parent.parent
    ruta_audio = raiz_proyecto / "data" / "audio_prueba.wav"

    # Esta función ya aplica Silero y devuelve una interpretación EMMA.
    emma = transcribir_audio(ruta_audio)

    if emma is None:
        hablar("No he podido reconocer una orden. Inténtalo de nuevo.")
        return

    # Por ahora hacemos una consulta de solo lectura, sin modificar datos.
    respuesta = preparar_respuesta(emma)
    hablar(respuesta)


if __name__ == "__main__":
    main()
