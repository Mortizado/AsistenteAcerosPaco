"""DataComponent: toda la lógica de dominio y persistencia del taller.

* Carga el catálogo (máquinas, piezas, planos) y lo expone con consultas.
* Normaliza nombres tolerando errores del ASR, acentos y alias (incluidos
  términos en francés) mediante coincidencia difusa.
* Persiste incidencias y partes en SQLite. Las escrituras **exigen** un
  :class:`ConfirmationToken` de un solo uso emitido por el InteractionManager
  tras una confirmación explícita del usuario: segunda barrera de seguridad,
  independiente del LLM.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import sqlite3
import threading
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text).casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in text).split())


def args_digest(tool: str, args: dict[str, Any]) -> str:
    payload = json.dumps({"tool": tool, "args": args}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ConfirmationToken:
    action_id: str
    tool: str
    digest: str
    confirmed_by: str              # modalidad con la que el usuario confirmó
    issued_at: float = field(default_factory=time.monotonic)


class ConfirmationRequired(PermissionError):
    """Se intentó una escritura irreversible sin confirmación explícita válida."""


class DataComponent:
    TOKEN_TTL_S = 120.0

    def __init__(self, catalog_path: Path, db_path: Path, blueprints_dir: Path):
        self.catalog_path = Path(catalog_path)
        self.db_path = Path(db_path)
        self.blueprints_dir = Path(blueprints_dir)
        self.catalog = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        self._used_tokens: set[str] = set()
        self._lock = threading.Lock()
        self._index_names()

    # ------------------------------------------------------------------
    # Índices y resolución difusa
    # ------------------------------------------------------------------
    def _index_names(self) -> None:
        self._machine_forms: dict[str, dict] = {}
        self._part_forms: dict[str, list[tuple[dict, dict]]] = {}
        for m in self.catalog["maquinas"]:
            for form in [m["nombre"], m["id"], *m.get("alias", [])]:
                self._machine_forms[normalize(form)] = m
            for p in m["piezas"]:
                for form in [p["nombre"], p.get("plural", ""), p["id"], p["referencia"], *p.get("alias", [])]:
                    if form:
                        options = self._part_forms.setdefault(normalize(form), [])
                        if all(q is not p for _, q in options):
                            options.append((m, p))

    @property
    def machines(self) -> list[dict]:
        return self.catalog["maquinas"]

    def machine_names(self) -> list[str]:
        return [m["nombre"] for m in self.machines]

    def part_names(self) -> list[str]:
        seen: list[str] = []
        for m in self.machines:
            for p in m["piezas"]:
                if p["nombre"] not in seen:
                    seen.append(p["nombre"])
        return seen

    def _fuzzy(self, text: str, forms: list[str], cutoff: float = 0.78) -> str | None:
        key = normalize(text)
        if not key:
            return None
        if key in forms:
            return key
        match = difflib.get_close_matches(key, forms, n=1, cutoff=cutoff)
        if match:
            return match[0]
        # coincidencia por inclusión ("la cizalla grande" -> "cizalla")
        contained = [f for f in forms if len(f) >= 4 and (f" {f} " in f" {key} ")]
        return max(contained, key=len) if contained else None

    def resolve_machine(self, text: str | None) -> dict | None:
        if not text:
            return None
        form = self._fuzzy(text, list(self._machine_forms))
        return self._machine_forms.get(form) if form else None

    def resolve_part(self, text: str | None, machine: dict | None = None) -> tuple[dict | None, dict | None, list[dict]]:
        """Devuelve (máquina, pieza, candidatas_ambiguas)."""
        if not text:
            return machine, None, []
        if machine is not None:
            forms = {}
            for p in machine["piezas"]:
                for f in [p["nombre"], p.get("plural", ""), p["id"], p["referencia"], *p.get("alias", [])]:
                    if f:
                        forms[normalize(f)] = p
            form = self._fuzzy(text, list(forms))
            if form:
                return machine, forms[form], []
            # el usuario nombró una pieza de otra máquina: seguimos buscando global
        form = self._fuzzy(text, list(self._part_forms))
        if not form:
            return machine, None, []
        options = self._part_forms[form]
        if len(options) == 1:
            return options[0][0], options[0][1], []
        return machine, None, [p for _, p in options]

    def mentions(self, text: str, cutoff: float = 0.8) -> tuple[set[str], set[str]]:
        """Máquinas y piezas mencionadas en una frase (n-gramas difusos 1-4 palabras).

        Sirve para *anclar* lo que propone el LLM: un nombre que el usuario no
        ha dicho ni está en el contexto no se acepta (evita sustituciones
        inventadas, p. ej. "husillo del torno" → "Punzón de la Plegadora").
        """
        words = normalize(text).split()
        machines: set[str] = set()
        parts: set[str] = set()
        mforms, pforms = list(self._machine_forms), list(self._part_forms)
        for n in (4, 3, 2, 1):
            for i in range(len(words) - n + 1):
                gram = " ".join(words[i:i + n])
                if len(gram) < 4:
                    continue
                for forms, index, out in ((mforms, self._machine_forms, machines), (pforms, self._part_forms, parts)):
                    hit = gram if gram in index else next(iter(difflib.get_close_matches(gram, forms, 1, cutoff)), None)
                    if hit is None:
                        continue
                    if out is machines:
                        out.add(index[hit]["nombre"])
                    else:
                        out.update(p["nombre"] for _, p in index[hit])
        return machines, parts

    def machine_of(self, part_name: str) -> set[str]:
        return {m["nombre"] for m in self.machines for p in m["piezas"] if p["nombre"] == part_name}

    def part_by_number(self, machine: dict, number: int, page: int | None = None) -> dict | None:
        for p in machine["piezas"]:
            if p["plano"]["numero"] == number and (page is None or p["plano"]["pagina"] == page):
                return p
        return None

    # ------------------------------------------------------------------
    # Consultas (reversibles)
    # ------------------------------------------------------------------
    def machine_summary(self, machine: dict) -> dict:
        return {"maquina": machine["nombre"], "modelo": machine.get("modelo"),
                "paginas": len(machine["paginas"]),
                "piezas": [{"nombre": p["nombre"], "numero": p["plano"]["numero"],
                            "pagina": p["plano"]["pagina"], "referencia": p["referencia"],
                            "stock": p["stock"]} for p in machine["piezas"]]}

    def technical_data(self, machine: dict, part: dict) -> dict:
        return {"maquina": machine["nombre"], "pieza": part["nombre"],
                "referencia": part["referencia"], "par_apriete_nm": part["par_apriete_nm"],
                "procedimiento": part["procedimiento"], "stock": part["stock"],
                "plano": part["plano"]}

    def stock(self, machine: dict, part: dict) -> int:
        return int(part["stock"])

    def blueprint(self, machine: dict, page: int) -> dict | None:
        for p in machine["paginas"]:
            if p["pagina"] == page:
                path = self.blueprints_dir / p["archivo"]
                return {"maquina": machine["nombre"], "pagina": page, "total_paginas": len(machine["paginas"]),
                        "titulo": p["titulo"], "ruta": str(path),
                        "piezas": [{"numero": q["plano"]["numero"], "nombre": q["nombre"]}
                                   for q in machine["piezas"] if q["plano"]["pagina"] == page]}
        return None

    def vocabulary(self) -> list[str]:
        terms = []
        for m in self.machines:
            terms.append(m["nombre"])
            terms.extend(p["nombre"] for p in m["piezas"])
        return terms

    def spoken_forms(self) -> dict[str, str]:
        """Forma normalizada (nombre, plural o alias) → nombre canónico del catálogo."""
        forms: dict[str, str] = {}
        for m in self.machines:
            for f in [m["nombre"], *m.get("alias", [])]:
                forms.setdefault(normalize(f), m["nombre"])
            for p in m["piezas"]:
                for f in [p["nombre"], p.get("plural", ""), *p.get("alias", [])]:
                    if f:
                        forms.setdefault(normalize(f), p["nombre"])
        return forms

    def catalog_for_prompt(self) -> str:
        """Catálogo compacto para el prompt: nombres exactos + 1-2 alias útiles."""
        lines = []
        for m in self.machines:
            parts = ", ".join(
                p["nombre"] + (f' ({"/".join(p.get("alias", [])[-2:])})' if p.get("alias") else "")
                for p in m["piezas"])
            lines.append(f'- {m["nombre"]} ({"/".join(m.get("alias", [])[-2:])}; {len(m["paginas"])} hojas): {parts}')
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Persistencia (irreversible) — protegida con token
    # ------------------------------------------------------------------
    def _check_token(self, token: Any, tool: str, args: dict[str, Any]) -> None:
        if not isinstance(token, ConfirmationToken):
            raise ConfirmationRequired(f"{tool}: falta confirmación explícita del usuario")
        if token.tool != tool or token.digest != args_digest(tool, args):
            raise ConfirmationRequired(f"{tool}: la confirmación no corresponde a esta acción")
        if time.monotonic() - token.issued_at > self.TOKEN_TTL_S:
            raise ConfirmationRequired(f"{tool}: la confirmación ha caducado")
        with self._lock:
            if token.action_id in self._used_tokens:
                raise ConfirmationRequired(f"{tool}: confirmación ya utilizada")
            self._used_tokens.add(token.action_id)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute("""CREATE TABLE IF NOT EXISTS incidencias (
            id INTEGER PRIMARY KEY, maquina TEXT NOT NULL, pieza TEXT NOT NULL,
            descripcion TEXT NOT NULL, gravedad TEXT NOT NULL CHECK (gravedad IN ('baja','media','alta')),
            confirmado_por TEXT NOT NULL, creado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS partes_trabajo (
            id INTEGER PRIMARY KEY, maquina TEXT NOT NULL, accion_realizada TEXT NOT NULL,
            duracion_minutos INTEGER NOT NULL CHECK (duracion_minutos > 0),
            observaciones TEXT NOT NULL DEFAULT '', confirmado_por TEXT NOT NULL,
            creado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        return conn

    def save_incident(self, args: dict[str, Any], token: ConfirmationToken) -> int:
        self._check_token(token, "registrar_incidencia", args)
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO incidencias(maquina, pieza, descripcion, gravedad, confirmado_por) VALUES (?,?,?,?,?)",
                (args["maquina"], args["pieza"], args["descripcion"], args["gravedad"], token.confirmed_by))
            return int(cur.lastrowid)

    def save_work_report(self, args: dict[str, Any], token: ConfirmationToken) -> int:
        self._check_token(token, "registrar_parte_trabajo", args)
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO partes_trabajo(maquina, accion_realizada, duracion_minutos, observaciones, confirmado_por)"
                " VALUES (?,?,?,?,?)",
                (args["maquina"], args["accion_realizada"], int(args["duracion_minutos"]),
                 args.get("observaciones", ""), token.confirmed_by))
            return int(cur.lastrowid)

    def recent_records(self, limit: int = 10) -> list[dict]:
        if not self.db_path.exists():
            return []
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT 'incidencia', id, maquina, pieza || ': ' || descripcion || ' (' || gravedad || ')', creado FROM incidencias "
                "UNION ALL SELECT 'parte', id, maquina, accion_realizada || ' · ' || duracion_minutos || ' min', creado "
                "FROM partes_trabajo ORDER BY 5 DESC LIMIT ?", (limit,)).fetchall()
        return [{"tipo": r[0], "id": r[1], "maquina": r[2], "detalle": r[3], "creado": r[4]} for r in rows]
