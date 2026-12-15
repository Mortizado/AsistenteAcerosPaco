"""Herramientas del dominio (function calling) con parámetros cerrados.

Cada herramienta declara un esquema JSON con ``enum`` generados a partir del
catálogo y un indicador ``irreversible``. El :class:`ToolExecutor` valida y
normaliza los argumentos que propone el LLM (nunca se confía en ellos),
completa los huecos con el contexto activo y ejecuta contra el DataComponent.

El ejecutor **no** decide si una acción irreversible está confirmada: eso es
responsabilidad exclusiva del InteractionManager, que entrega el
``ConfirmationToken``; sin él, el DataComponent rechaza la escritura.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional

from .context import DialogContext
from .data_component import ConfirmationToken, DataComponent

DATO = ["par_apriete", "referencia", "procedimiento", "todo"]
NAV_ACCIONES = ["siguiente_pagina", "pagina_anterior", "zoom_in", "zoom_out", "reset_zoom", "desplazar"]
DIRECCIONES = ["arriba", "abajo", "izquierda", "derecha"]
GRAVEDAD = ["baja", "media", "alta"]
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 1.0, 4.0, 1.25
PAN_STEP = 120

# Firmas tipadas de referencia (documentación / autocomprobación).
SIGNATURES: dict[str, str] = {
    "consultar_dato_tecnico": "(maquina, pieza, dato: Literal['par_apriete','referencia','procedimiento','todo'])",
    "consultar_maquina": "(maquina)",
    "consultar_stock": "(maquina, pieza)",
    "mostrar_despiece": "(maquina, pagina: int = 1)",
    "navegar_vista": "(accion: Literal['siguiente_pagina','pagina_anterior','zoom_in','zoom_out','reset_zoom','desplazar'], direccion: Optional[str] = None)",
    "seleccionar_pieza": "(maquina, pieza_o_numero)",
    "registrar_incidencia": "(maquina, pieza, descripcion, gravedad: Literal['baja','media','alta'])",
    "registrar_parte_trabajo": "(maquina, accion_realizada, duracion_minutos: int, observaciones: str = '')",
    "cancelar_accion_actual": "()",
}
DatoTecnico = Literal["par_apriete", "referencia", "procedimiento", "todo"]
Gravedad = Literal["baja", "media", "alta"]
Direccion = Optional[Literal["arriba", "abajo", "izquierda", "derecha"]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    properties: dict[str, dict[str, Any]]
    required: tuple[str, ...]
    irreversible: bool
    internal: bool = False  # solo se ofrece al LLM en estados concretos

    def schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": self.properties, "required": list(self.required)}}}


@dataclass
class ToolResult:
    ok: bool
    speech: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    data: dict[str, Any] = field(default_factory=dict)
    view: dict[str, Any] | None = None
    context: dict[str, Any] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)

    def for_llm(self) -> dict[str, Any]:
        return {"ok": self.ok, "respuesta": self.speech, "datos": self.data, "faltan": self.missing}


class ValidationError(ValueError):
    def __init__(self, speech: str, missing: list[str] | None = None, partial: dict | None = None):
        super().__init__(speech)
        self.speech = speech
        self.missing = missing or []
        self.partial = partial or {}  # ojo: no usar .args (atributo reservado de BaseException)


def articulo(nombre: str) -> str:
    first = nombre.split()[0].casefold()
    return "la" if first.endswith("a") or first in {"matriz"} else "el"


def de(nombre: str) -> str:
    return f"de la {nombre}" if articulo(nombre) == "la" else f"del {nombre}"


def de_pieza(nombre: str) -> str:
    """"del rodamiento", "de la cuchilla" (piezas en minúscula, máquinas no)."""
    return de(nombre.lower())


def build_specs(data: DataComponent) -> dict[str, ToolSpec]:
    # Omitibles: si faltan se toman de maquina_activa / pieza_activa del contexto.
    maquina = {"type": "string", "enum": data.machine_names()}
    pieza = {"type": "string", "enum": data.part_names()}
    specs = [
        ToolSpec("consultar_dato_tecnico",
                 "Dato técnico de una pieza.",
                 {"maquina": maquina, "pieza": pieza, "dato": {"type": "string", "enum": DATO}},
                 ("dato",), irreversible=False),
        ToolSpec("consultar_maquina", "Consulta una máquina: qué piezas tiene y sus hojas de despiece.",
                 {"maquina": maquina}, (), irreversible=False),
        ToolSpec("consultar_stock", "Stock de repuestos de una pieza.",
                 {"maquina": maquina, "pieza": pieza}, (), irreversible=False),
        ToolSpec("mostrar_despiece", "Muestra el plano de despiece.",
                 {"maquina": maquina, "pagina": {"type": "integer", "minimum": 1}},
                 (), irreversible=False),
        ToolSpec("navegar_vista", "Hoja, zoom o desplazamiento del plano visible.",
                 {"accion": {"type": "string", "enum": NAV_ACCIONES},
                  "direccion": {"type": "string", "enum": DIRECCIONES}},
                 ("accion",), irreversible=False),
        ToolSpec("seleccionar_pieza", "Resalta una pieza por nombre o número del plano.",
                 {"maquina": maquina, "pieza_o_numero": {"type": "string"}},
                 ("pieza_o_numero",), irreversible=False),
        ToolSpec("registrar_incidencia",
                 "Propone registrar una incidencia (irreversible, el sistema confirma).",
                 {"maquina": maquina, "pieza": pieza,
                  "descripcion": {"type": "string"},
                  "gravedad": {"type": "string", "enum": GRAVEDAD}},
                 ("descripcion", "gravedad"), irreversible=True),
        ToolSpec("registrar_parte_trabajo",
                 "Propone guardar un parte de trabajo (irreversible, el sistema confirma).",
                 {"maquina": maquina,
                  "accion_realizada": {"type": "string"},
                  "duracion_minutos": {"type": "integer", "minimum": 1, "maximum": 1440},
                  "observaciones": {"type": "string"}},
                 ("accion_realizada", "duracion_minutos"), irreversible=True),
        ToolSpec("cancelar_accion_actual", "Cancela lo que esté en curso o pendiente.",
                 {}, (), irreversible=False),
        ToolSpec("responder_confirmacion",
                 "Respuesta del usuario a la confirmación pendiente.",
                 {"respuesta": {"type": "string", "enum": ["si", "no"]}}, ("respuesta",),
                 irreversible=False, internal=True),
    ]
    return {s.name: s for s in specs}


class ToolExecutor:
    def __init__(self, data: DataComponent, context: DialogContext):
        self.data = data
        self.ctx = context
        self.specs = build_specs(data)
        self._handlers: dict[str, Callable[[dict[str, Any], ConfirmationToken | None], ToolResult]] = {
            "consultar_dato_tecnico": self._dato_tecnico,
            "consultar_maquina": self._maquina,
            "consultar_stock": self._stock,
            "mostrar_despiece": self._despiece,
            "navegar_vista": self._navegar,
            "seleccionar_pieza": self._seleccionar,
            "registrar_incidencia": self._incidencia,
            "registrar_parte_trabajo": self._parte,
        }

    def schemas(self, *, include_internal: bool = False) -> list[dict[str, Any]]:
        return [s.schema() for s in self.specs.values() if include_internal or not s.internal]

    def is_irreversible(self, name: str) -> bool:
        return self.specs[name].irreversible

    # ------------------------------------------------------------------
    # Validación y normalización
    # ------------------------------------------------------------------
    def _machine(self, args: dict[str, Any], *, required: bool = True) -> dict | None:
        raw = args.get("maquina") or self.ctx.get("maquina_activa")
        machine = self.data.resolve_machine(raw) if raw else None
        if raw and machine is None:
            raise ValidationError(f"No tengo ninguna máquina llamada {raw}. Tengo "
                                  f"{', '.join(self.data.machine_names())}.", ["maquina"])
        if machine is None and required:
            raise ValidationError("¿De qué máquina?", ["maquina"])
        return machine

    def _machine_and_part(self, args: dict[str, Any]) -> tuple[dict, dict]:
        explicit_machine = args.get("maquina")
        machine = self._machine(args, required=False)
        raw_part = args.get("pieza") or (None if explicit_machine and explicit_machine != self.ctx.get("maquina_activa")
                                         else self.ctx.get("pieza_activa"))
        if not raw_part:
            raise ValidationError(f"¿Qué pieza{' ' + de(machine['nombre']) if machine else ''}?", ["pieza"])
        found_machine, part, ambiguous = self.data.resolve_part(raw_part, machine)
        if ambiguous:
            raise ValidationError(f"{raw_part} aparece en varias máquinas. ¿En cuál?", ["maquina"])
        if part is None:
            where = f" en la máquina {machine['nombre']}" if machine else ""
            raise ValidationError(f"No encuentro la pieza {raw_part}{where}.", ["pieza"])
        if machine is not None and found_machine is not machine and explicit_machine:
            raise ValidationError(f"{part['nombre']} no es una pieza {de(machine['nombre'])}.", ["pieza"])
        return found_machine, part

    def validate(self, name: str, raw: Any) -> dict[str, Any]:
        """Comprueba tipos/enums/rangos y devuelve argumentos limpios."""
        if name not in self.specs:
            raise ValidationError("Esa acción no está disponible.")
        spec = self.specs[name]
        if raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise ValidationError("Argumentos no válidos.")
        args = {k: v for k, v in raw.items() if k in spec.properties and v not in (None, "", "null")}
        for key, schema in spec.properties.items():
            if key not in args:
                continue
            value = args[key]
            if schema["type"] == "integer":
                try:
                    value = int(float(value))
                except (TypeError, ValueError):
                    raise ValidationError(f"El valor de {key} debe ser un número.", [key])
                lo, hi = schema.get("minimum"), schema.get("maximum")
                if (lo is not None and value < lo) or (hi is not None and value > hi):
                    raise ValidationError(f"El valor de {key} está fuera de rango.", [key])
            else:
                value = str(value).strip()[:300]
                if "enum" in schema and key not in ("maquina", "pieza"):
                    match = {e.casefold(): e for e in schema["enum"]}.get(value.casefold().replace(" ", "_"))
                    if match is None:
                        raise ValidationError(f"Valor no permitido para {key}.", [key])
                    value = match
            args[key] = value
        missing = [k for k in spec.required if k not in args]
        if missing:
            raise ValidationError(self._ask_for(name, missing), missing, args)
        return args

    @staticmethod
    def _ask_for(name: str, missing: list[str]) -> str:
        questions = {"gravedad": "¿Qué gravedad le pongo: baja, media o alta?",
                     "descripcion": "¿Qué le pasa a la pieza?",
                     "duracion_minutos": "¿Cuántos minutos te ha llevado?",
                     "accion_realizada": "¿Qué trabajo has hecho?",
                     "dato": "¿Qué dato necesitas: par de apriete, referencia o procedimiento?",
                     "accion": "¿Qué quieres hacer con el plano?",
                     "pieza_o_numero": "¿Qué pieza o qué número del plano?"}
        return questions.get(missing[0], f"Me falta: {', '.join(missing)}.")

    def complete(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Resuelve máquina/pieza con el contexto para tener argumentos canónicos.

        Para herramientas irreversibles el resultado es exactamente lo que se
        mostrará al usuario y lo que se guardará (el token se firma sobre ello).
        """
        args = dict(args)
        if name in ("consultar_dato_tecnico", "consultar_stock", "registrar_incidencia"):
            machine, part = self._machine_and_part(args)
            args.update(maquina=machine["nombre"], pieza=part["nombre"])
        elif name in ("consultar_maquina", "mostrar_despiece", "registrar_parte_trabajo", "seleccionar_pieza"):
            args["maquina"] = self._machine(args)["nombre"]
        if name == "mostrar_despiece":
            args["pagina"] = int(args.get("pagina", 1))
        if name == "registrar_parte_trabajo":
            args.setdefault("observaciones", "")
        if name == "navegar_vista" and args["accion"] == "desplazar" and "direccion" not in args:
            raise ValidationError("¿Hacia dónde lo muevo: arriba, abajo, izquierda o derecha?", ["direccion"], args)
        return args

    # ------------------------------------------------------------------
    # Descripciones habladas
    # ------------------------------------------------------------------
    def describe(self, name: str, args: dict[str, Any]) -> str:
        m = args.get("maquina", "")
        if name == "registrar_incidencia":
            return (f"Voy a registrar una incidencia de gravedad {args['gravedad']} en {articulo(args['pieza'])} "
                    f"{args['pieza'].lower()} {de(m)}: {args['descripcion']}. ¿Lo confirmo?")
        if name == "registrar_parte_trabajo":
            return (f"Voy a guardar un parte {de(m)}: {args['accion_realizada']}, {args['duracion_minutos']} minutos. "
                    "¿Lo confirmo?")
        if name == "consultar_dato_tecnico":
            dato = {"par_apriete": "el par de apriete", "referencia": "la referencia",
                    "procedimiento": "el procedimiento", "todo": "los datos"}[args["dato"]]
            return f"¿Quieres {dato} {de_pieza(args['pieza'])} {de(m)}?"
        if name == "consultar_maquina":
            return f"¿Quieres que te cuente qué tiene {articulo(m)} {m}?"
        if name == "consultar_stock":
            return f"¿Quieres saber el stock de {args['pieza'].lower()} {de(m)}?"
        if name == "mostrar_despiece":
            return f"¿Te muestro el despiece {de(m)}?"
        if name == "seleccionar_pieza":
            return f"¿Selecciono {args['pieza_o_numero']} {de(m)}?"
        if name == "navegar_vista":
            return "¿Muevo el plano como has dicho?"
        return "¿Lo hago?"

    def fields(self, name: str, args: dict[str, Any]) -> list[tuple[str, str]]:
        """Campos que se muestran en pantalla antes de confirmar (perfil Mariano)."""
        if name == "registrar_incidencia":
            machine, part = self._machine_and_part(args)
            plano = part["plano"]
            return [("Máquina", machine["nombre"]),
                    ("Pieza", f'{part["nombre"]} (hoja {plano["pagina"]}, n.º {plano["numero"]})'),
                    ("Gravedad", args["gravedad"]), ("Descripción", args["descripcion"])]
        if name == "registrar_parte_trabajo":
            out = [("Máquina", args["maquina"]), ("Acción realizada", args["accion_realizada"]),
                   ("Tiempo", f'{args["duracion_minutos"]} min')]
            if args.get("observaciones"):
                out.append(("Observaciones", args["observaciones"]))
            return out
        return []

    def preview(self, name: str, args: dict[str, Any]) -> ToolResult | None:
        """Eco visual previo a la confirmación: la pieza de la incidencia, resaltada
        en rojo en su hoja del despiece. No guarda nada."""
        if name != "registrar_incidencia":
            return None
        try:
            machine, part = self._machine_and_part(args)
        except ValidationError:
            return None
        plano = part["plano"]
        return self._show_page(machine, plano["pagina"], highlight=plano["numero"], speech="",
                               tool="preview", args=args, part=part["nombre"])

    # ------------------------------------------------------------------
    # Ejecución
    # ------------------------------------------------------------------
    def execute(self, name: str, args: dict[str, Any], token: ConfirmationToken | None = None) -> ToolResult:
        handler = self._handlers.get(name)
        if handler is None:
            return ToolResult(False, "Esa acción no está disponible.", name, args)
        try:
            return handler(args, token)
        except ValidationError as exc:
            return ToolResult(False, exc.speech, name, args, missing=exc.missing)

    def _dato_tecnico(self, args, _token) -> ToolResult:
        machine, part = self._machine_and_part(args)
        info = self.data.technical_data(machine, part)
        nombre = f"{articulo(part['nombre'])} {part['nombre'].lower()}"
        dato = args["dato"]
        if dato == "par_apriete":
            speech = f"El par de apriete {de_pieza(part['nombre'])} es de {part['par_apriete_nm']} newton metro."
        elif dato == "referencia":
            speech = f"La referencia {de_pieza(part['nombre'])} es {self._spell_ref(part['referencia'])}."
        elif dato == "procedimiento":
            speech = part["procedimiento"]
        else:
            speech = (f"{nombre.capitalize()}: referencia {self._spell_ref(part['referencia'])}, "
                      f"par de apriete {part['par_apriete_nm']} newton metro, y quedan {part['stock']} en almacén.")
        return ToolResult(True, speech, "consultar_dato_tecnico", args, data=info,
                          view={"view": "pieza", "detalle": info, "dato": dato},
                          context={"maquina_activa": machine["nombre"], "pieza_activa": part["nombre"],
                                   "vista_activa": "pieza"})

    @staticmethod
    def _spell_ref(ref: str) -> str:
        # "ROD-6205-2RS" -> "R O D, 6205, 2 R S" para que el TTS la deletree
        chunks = []
        for chunk in ref.split("-"):
            chunks.append(chunk if chunk.isdigit() else " ".join(chunk))
        return ", ".join(chunks)

    def _maquina(self, args, _token) -> ToolResult:
        machine = self._machine(args)
        names = [p["nombre"].lower() for p in machine["piezas"]]
        lista = ", ".join(names[:-1]) + " y " + names[-1] if len(names) > 1 else names[0]
        hojas = len(machine["paginas"])
        speech = (f"{articulo(machine['nombre']).capitalize()} {machine['nombre']} tiene {len(names)} piezas: {lista}. "
                  f"Su despiece tiene {hojas} hoja{'s' if hojas > 1 else ''}. ¿Qué necesitas?")
        summary = self.data.machine_summary(machine)
        return ToolResult(True, speech, "consultar_maquina", args, data=summary,
                          view={"view": "maquina", "resumen": summary},
                          context={"maquina_activa": machine["nombre"], "pieza_activa": None, "vista_activa": "maquina"})

    def _stock(self, args, _token) -> ToolResult:
        machine, part = self._machine_and_part(args)
        n = self.data.stock(machine, part)
        nombre = part["nombre"].lower()
        if n == 0:
            speech = f"No queda ningún repuesto de {nombre} en almacén."
        elif n == 1:
            speech = f"Queda una unidad de {nombre} en almacén."
        else:
            speech = f"Hay {n} unidades de {nombre} en almacén."
        info = self.data.technical_data(machine, part)
        return ToolResult(True, speech, "consultar_stock", args, data={"stock": n, **info},
                          view={"view": "pieza", "detalle": info, "dato": "stock"},
                          context={"maquina_activa": machine["nombre"], "pieza_activa": part["nombre"],
                                   "vista_activa": "pieza"})

    def _show_page(self, machine: dict, page: int, *, zoom=1.0, pan=(0, 0), highlight=None,
                   speech: str, tool: str, args: dict, part: str | None = None) -> ToolResult:
        bp = self.data.blueprint(machine, page)
        if bp is None:
            total = len(machine["paginas"])
            return ToolResult(False, f"{machine['nombre']} solo tiene {total} hoja{'s' if total > 1 else ''}.", tool, args)
        ctx = {"maquina_activa": machine["nombre"], "pagina_despiece": page, "nivel_zoom": zoom,
               "desplazamiento": list(pan), "vista_activa": "despiece"}
        if part is not None:
            ctx["pieza_activa"] = part
        return ToolResult(True, speech, tool, args, data=bp, context=ctx,
                          view={"view": "despiece", "blueprint": bp, "zoom": zoom,
                                "pan": list(pan), "highlight": highlight})

    def _despiece(self, args, _token) -> ToolResult:
        machine = self._machine(args)
        page = int(args.get("pagina", 1))
        title = next((p["titulo"] for p in machine["paginas"] if p["pagina"] == page), "")
        speech = f"Aquí tienes el despiece {de(machine['nombre'])}, hoja {page}: {title.lower()}."
        return self._show_page(machine, page, speech=speech, tool="mostrar_despiece", args=args)

    def _navegar(self, args, _token) -> ToolResult:
        machine_name, page = self.ctx.get("maquina_activa"), self.ctx.get("pagina_despiece")
        if not machine_name or not page:
            return ToolResult(False, "Primero dime qué despiece quieres ver.", "navegar_vista", args,
                              missing=["maquina"])
        machine = self.data.resolve_machine(machine_name)
        zoom, pan = float(self.ctx.get("nivel_zoom")), list(self.ctx.get("desplazamiento"))
        accion = args["accion"]
        speech = ""
        if accion == "siguiente_pagina":
            if page >= len(machine["paginas"]):
                return ToolResult(False, "Ya estás en la última hoja.", "navegar_vista", args)
            page, zoom, pan, speech = page + 1, 1.0, [0, 0], f"Hoja {page + 1}."
        elif accion == "pagina_anterior":
            if page <= 1:
                return ToolResult(False, "Ya estás en la primera hoja.", "navegar_vista", args)
            page, zoom, pan, speech = page - 1, 1.0, [0, 0], f"Hoja {page - 1}."
        elif accion == "zoom_in":
            zoom = min(ZOOM_MAX, round(zoom * ZOOM_STEP, 3))
            speech = "Ampliado." if zoom < ZOOM_MAX else "Zoom al máximo."
        elif accion == "zoom_out":
            zoom = max(ZOOM_MIN, round(zoom / ZOOM_STEP, 3))
            speech = "Reducido."
        elif accion == "reset_zoom":
            zoom, pan, speech = 1.0, [0, 0], "Vista completa."
        elif accion == "desplazar":
            dx, dy = {"arriba": (0, -1), "abajo": (0, 1), "izquierda": (-1, 0), "derecha": (1, 0)}[args["direccion"]]
            pan = [pan[0] + dx * PAN_STEP, pan[1] + dy * PAN_STEP]
            speech = f"Muevo a la {args['direccion']}." if args["direccion"] in ("izquierda", "derecha") else f"Muevo hacia {args['direccion']}."
        return self._show_page(machine, page, zoom=zoom, pan=pan, speech=speech, tool="navegar_vista", args=args)

    def _seleccionar(self, args, _token) -> ToolResult:
        machine = self._machine(args)
        raw = str(args["pieza_o_numero"]).strip()
        part = None
        digits = "".join(c for c in raw if c.isdigit())
        if digits:
            page = self.ctx.get("pagina_despiece") if self.ctx.get("maquina_activa") == machine["nombre"] else None
            part = self.data.part_by_number(machine, int(digits), page) or self.data.part_by_number(machine, int(digits))
        if part is None:
            _, part, _ = self.data.resolve_part(raw, machine)
            if part is not None and part not in machine["piezas"]:
                part = None
        if part is None:
            return ToolResult(False, f"No encuentro {raw} en {machine['nombre']}.", "seleccionar_pieza", args,
                              missing=["pieza_o_numero"])
        n, page = part["plano"]["numero"], part["plano"]["pagina"]
        speech = f"Número {n}: {part['nombre'].lower()}. Referencia {self._spell_ref(part['referencia'])}."
        result = self._show_page(machine, page, highlight=n, speech=speech, tool="seleccionar_pieza",
                                 args=args, part=part["nombre"])
        result.data["pieza"] = self.data.technical_data(machine, part)
        return result

    def _incidencia(self, args, token) -> ToolResult:
        record_id = self.data.save_incident(args, token)  # lanza ConfirmationRequired sin token válido
        return ToolResult(True, f"Incidencia registrada con el número {record_id}.", "registrar_incidencia", args,
                          data={"id": record_id}, view={"view": "registros", "ultimo": {"tipo": "incidencia",
                                                                                         "id": record_id, **args}},
                          context={"maquina_activa": args["maquina"], "pieza_activa": args["pieza"]})

    def _parte(self, args, token) -> ToolResult:
        record_id = self.data.save_work_report(args, token)
        return ToolResult(True, f"Parte de trabajo guardado con el número {record_id}.", "registrar_parte_trabajo",
                          args, data={"id": record_id},
                          view={"view": "registros", "ultimo": {"tipo": "parte", "id": record_id, **args}},
                          context={"maquina_activa": args["maquina"]})
