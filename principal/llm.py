"""Prueba de herramientas de Ollama para Asistente Paco.

El modelo puede solicitar herramientas, pero Python las ejecuta
utilizando solamente los datos reales del catálogo del taller.
"""

import json

from ollama import chat
from .voz_salida import hablar
from .estado_dialogo import EstadoDialogo
from .catalogo import list_machines


MODELO = "qwen3:4b-instruct"
estado_dialogo = EstadoDialogo()

# Primera herramienta del dominio: consultar el catálogo existente.
def listar_maquinas() -> str:
    """Devuelve los nombres de las máquinas disponibles en el taller."""
    catalogo = list_machines()
    nombres = [maquina["nombre"] for maquina in catalogo["maquinas"]]
    return json.dumps({"maquinas": nombres}, ensure_ascii=False)


# Segunda herramienta del dominio: buscar las piezas de una máquina concreta.
def consultar_piezas(nombre_maquina: str) -> str:
    """Consulta las piezas de una máquina del taller.

    Args:
        nombre_maquina: Nombre de la máquina, por ejemplo Cizalla o Plegadora.
    """
    catalogo = list_machines()

    # Validar la máquina con el catálogo. No aceptar nombres inventados por el LLM.
    for maquina in catalogo["maquinas"]:
        if maquina["nombre"].casefold() == nombre_maquina.strip().casefold():
            piezas = [
                pieza["nombre"]
                for pieza in maquina.get("piezas", [])
                if "nombre" in pieza
            ]
            return json.dumps(
                {"maquina": maquina["nombre"], "piezas": piezas},
                ensure_ascii=False,
            )

    # Si la máquina no está registrada, no inventar ninguna pieza.
    return json.dumps(
        {"error": "Máquina no encontrada en el catálogo", "maquina": nombre_maquina},
        ensure_ascii=False,
    )


def main(pregunta=None):
    # Lista blanca: son las ÚNICAS herramientas que permitimos ejecutar.
    herramientas_permitidas = {
        "listar_maquinas": listar_maquinas,
        "consultar_piezas": consultar_piezas,
    }

    # Esta pregunta fija nos permite probar la segunda herramienta primero.
    if pregunta is None:
     pregunta = input("Tú: ").strip()
    if not pregunta:
     print("No escribiste ninguna consulta.")
     return

    # NUEVO: detectar automáticamente la máquina mencionada.
    # Por ejemplo: "Quiero consultar la Cizalla".
    maquinas_mencionadas = [
        maquina["nombre"]
        for maquina in list_machines()["maquinas"]
        if maquina["nombre"].casefold() in pregunta.casefold()
    ]

    # Recordar la máquina cuando se menciona exactamente una.
    
    # Si el usuario menciona exactamente una máquina,
    # guardarla en nuestra memoria.
    if len(maquinas_mencionadas) == 1:
        nombre_maquina = maquinas_mencionadas[0]

        estado_dialogo.confirmar(maquina=nombre_maquina)
        print("Máquina recordada:", nombre_maquina)

        # Detectar si el usuario solamente quiere seleccionar
        # una máquina, sin solicitar todavía información específica.
        texto_normalizado = pregunta.casefold().strip(" .!?¿¡")

        consultas_seleccion = (
            f"quiero consultar la {nombre_maquina.casefold()}",
            f"quiero consultar el {nombre_maquina.casefold()}",
            f"consultar la {nombre_maquina.casefold()}",
        )

        if texto_normalizado in consultas_seleccion:

            # Si ya sabemos qué máquina quiere consultar,
            # no necesitamos preguntárselo nuevamente.
            respuesta = (
                f"Perfecto, he seleccionado la máquina "
                f"{nombre_maquina}. ¿Qué necesitas saber sobre ella?"
            )

            hablar(respuesta)
            return


    # AQUÍ CONTINÚA TU CÓDIGO ANTERIOR.
    # Comprobar si el usuario está preguntando por las piezas
    # de una máquina que ya seleccionó anteriormente.
    texto = pregunta.casefold()

    # Recuperar la máquina confirmada en nuestro estado JSON.
    maquina_actual = estado_dialogo.confirmados["maquina"]

        # Comprobar si el usuario está preguntando por las piezas
    # de una máquina que ya seleccionó anteriormente.
    texto = pregunta.casefold()

    # Recuperar la máquina confirmada en nuestro estado JSON.
    maquina_actual = estado_dialogo.confirmados["maquina"]

    # Comprobar si el usuario mencionó explícitamente otra máquina.
    catalogo = list_machines()
    menciona_maquina = any(
        maquina["nombre"].casefold() in texto
        for maquina in catalogo["maquinas"]
    )

    # Identificar preguntas como:
    # "¿Qué piezas tiene esa máquina?"
    # "¿Y qué piezas tiene?"
    pide_piezas = any(
        expresion in texto
      for expresion in (
                "qué",
                "que",
                "tiene",
                "cuáles",
                "cuales",
                "consultar",
                "mostrar",
                "dime",
                "ver",
            )
    )

    # Si la máquina ya está confirmada y no mencionó otra,
    # consultar directamente las piezas de la máquina recordada.
    if maquina_actual and pide_piezas and not menciona_maquina:

        print("Memoria utilizada:", estado_dialogo.obtener_json())

        # Consultar el catálogo real, sin inventar información.
        datos = json.loads(consultar_piezas(maquina_actual))

        if "error" in datos:
            respuesta = "No he encontrado esa máquina en el catálogo."
        else:
            piezas = ", ".join(datos["piezas"])
            respuesta = (
                f"La {datos['maquina']} tiene estas piezas: {piezas}."
            )

        # Responder con la voz de Paco.
        hablar(respuesta)
        return

    mensajes = [
         {
        "role": "system",
        "content": (
            "Estado actual del diálogo en formato JSON: "
            f"{estado_dialogo.obtener_json()}. "
            "Si el usuario pregunta por 'esa máquina' o "
            "'qué piezas tiene', utiliza la máquina guardada "
            "en el estado, siempre que no sea null. "
            "Si no existe una máquina seleccionada, pregunta cuál desea consultar. "
            "No inventes información del catálogo."
        ),
    },
    ]

    print("Consultando a Qwen...")
    uso_herramientas = False

    # El modelo puede querer consultar máquinas antes de consultar sus piezas.
    # Limitamos los turnos para evitar un bucle indefinido.
    for _ in range(4):
        respuesta = chat(
            model=MODELO,
            messages=mensajes,
            tools=[listar_maquinas, consultar_piezas],
            options={"temperature": 0},
        )

        llamadas = respuesta.message.tool_calls or []
        if not llamadas:
            if not uso_herramientas:
                print("Paco: No pude verificar los datos del catálogo.")
            else:
                hablar(respuesta.message.content)
            return

        mensajes.append(respuesta.message)

        for llamada in llamadas:
            nombre = llamada.function.name
            argumentos = llamada.function.arguments or {}
            funcion = herramientas_permitidas.get(nombre)

            # Comprobar tanto el nombre de la herramienta como sus argumentos.
            if funcion is None:
                resultado = json.dumps({"error": "Herramienta no autorizada"})
            elif nombre == "listar_maquinas":
                resultado = funcion()
                uso_herramientas = True
            elif nombre == "consultar_piezas":
                maquina = argumentos.get("nombre_maquina") if isinstance(argumentos, dict) else None
                if not isinstance(maquina, str) or not maquina.strip():
                    resultado = json.dumps({"error": "Falta el nombre de la máquina"})
                else:
                    resultado = funcion(maquina)
                uso_herramientas = True
            else:
                resultado = json.dumps({"error": "Argumentos no admitidos"})

            print("Herramienta solicitada:", nombre)
            print("Resultado del catálogo:", resultado)

            # El resultado se devuelve al modelo para redactar su respuesta.
            mensajes.append({
                "role": "tool",
                "tool_name": nombre,
                "content": resultado,
            })

    print("Paco: La consulta llegó al límite de pasos permitidos.")


if __name__ == "__main__":
    main()
