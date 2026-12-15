"""Herramientas de Ollama que proponen acciones para el gestor de voz."""

import asyncio
import json
from time import perf_counter

from ollama import AsyncClient, ResponseError
from httpx import HTTPError, TimeoutException

from .catalogo import vocabulario_taller
from .llm import MODELO


from .prompt_voz import PROMPT_SISTEMA

# Estas herramientas solo producen propuestas. El gestor valida y confirma escrituras.
HERRAMIENTAS = {
    "consultar_piezas": ("Listar las piezas de una máquina. Reversible.", ("maquina",)),
    "consultar_dato": ("Consultar un dato técnico de una pieza. Reversible.", ("maquina", "pieza", "dato")),
    "mostrar_despiece": ("Mostrar el despiece disponible. Reversible.", ("maquina",)),
    "navegar": ("Navegar por la interfaz. Reversible.", ("direccion",)),
    "registrar_incidencia": ("Proponer un registro irreversible. Requiere confirmación.", ("maquina", "pieza", "estado")),
    "anadir_parte": ("Proponer un parte irreversible. Requiere confirmación.", ("detalle",)),
}
ENUMS = {
    "dato": ["referencia", "par de apriete", "repuestos"],
    "direccion": ["siguiente página", "página anterior", "ampliar", "reducir"],
    "estado": ["dañado", "dañada", "desgastada", "desgastado", "desgaste"],
}
PLANTILLAS = {
    "consultar_piezas": "Qué piezas tiene {maquina}",
    "consultar_dato": "Qué {dato} tiene {pieza} de {maquina}",
    "mostrar_despiece": "Muestra el despiece de {maquina}",
    "navegar": "{direccion}",
    "registrar_incidencia": "Registra una incidencia de {pieza} de {maquina}: {estado}",
    "anadir_parte": "Registra el parte: {detalle}",
}


async def _esperar_generacion(generar, cancelado, limite=12, *,
                              recibido=None, espera_inicial=8):
    """Cerrar la solicitud incluso si Ollama aún no envió el primer token."""
    if cancelado():
        return []
    tarea = asyncio.create_task(generar())
    try:
        inicio = perf_counter()
        async with asyncio.timeout(limite):
            while not tarea.done():
                if cancelado():
                    return []
                if recibido is not None and not recibido() and perf_counter() - inicio >= espera_inicial:
                    raise TimeoutError("Ollama no ha enviado el primer fragmento")
                await asyncio.wait({tarea}, timeout=0.03)
            return [] if cancelado() else tarea.result()
    finally:
        if not tarea.done():
            tarea.cancel()
            await asyncio.gather(tarea, return_exceptions=True)


def interpretar(texto, contexto, catalogo, cancelado, *, marcar=None):
    nombres = {
        "maquina": [m["nombre"] for m in catalogo["maquinas"]],
        "pieza": sorted({p["nombre"] for m in catalogo["maquinas"] for p in m["piezas"]}),
        **ENUMS,
    }
    herramientas = []
    for nombre, (descripcion, campos) in HERRAMIENTAS.items():
        propiedades = {}
        for campo in campos:
            propiedades[campo] = {"type": "string"}
            if campo in nombres:
                propiedades[campo]["enum"] = nombres[campo]
        herramientas.append({
            "type": "function",
            "function": {
                "name": nombre, "description": descripcion,
                "parameters": {"type": "object", "properties": propiedades, "required": list(campos)},
            },
        })

    primer_token = True

    async def generar():
        nonlocal primer_token
        inicio = perf_counter()
        cliente = AsyncClient(timeout=12)
        try:
            respuesta = await cliente.chat(
                model=MODELO,
                messages=[
                    {"role": "system", "content": PROMPT_SISTEMA + vocabulario_taller(catalogo) + "\nContexto confirmado: " + json.dumps(contexto, ensure_ascii=False)},
                    {"role": "user", "content": texto},
                ],
                tools=herramientas, think=False, keep_alive="10m",
                options={"temperature": 0, "num_predict": 128},
                stream=True,
            )
            llamadas = []
            try:
                async for fragmento in respuesta:
                    if primer_token and (fragmento.message.content or fragmento.message.tool_calls):
                        print(f"Primer fragmento de Ollama: {(perf_counter() - inicio) * 1000:.1f} ms")
                        if marcar:
                            marcar("primer_fragmento_ollama")
                        primer_token = False
                    llamadas.extend(fragmento.message.tool_calls or [])
            finally:
                await respuesta.aclose()
            return llamadas
        finally:
            await cliente.close()

    try:
        llamadas = asyncio.run(_esperar_generacion(
            generar, cancelado, recibido=lambda: not primer_token,
        ))
    except (TimeoutError, TimeoutException):
        if marcar:
            marcar("timeout_ollama")
        return None
    except (ConnectionError, ResponseError, HTTPError) as error:
        if marcar:
            marcar("error_ollama")
        print(f"Ollama no pudo interpretar la consulta ({type(error).__name__}): {error}")
        return None

    if len(llamadas) != 1:
        return None
    funcion = llamadas[0].function
    if funcion.name not in HERRAMIENTAS:
        return None
    argumentos = funcion.arguments
    campos = HERRAMIENTAS[funcion.name][1]
    if not isinstance(argumentos, dict) or set(argumentos) != set(campos):
        return None
    for campo, valor in argumentos.items():
        if not isinstance(valor, str) or not valor.strip() or len(valor) > 500:
            return None
        if campo in nombres and valor not in nombres[campo]:
            return None
    if "pieza" in argumentos:
        maquina = next((m for m in catalogo["maquinas"] if m["nombre"] == argumentos["maquina"]), None)
        if not maquina or not any(p["nombre"] == argumentos["pieza"] for p in maquina["piezas"]):
            return None
    return PLANTILLAS[funcion.name].format(**argumentos)
