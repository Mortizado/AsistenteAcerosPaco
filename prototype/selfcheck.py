"""Autocomprobación de arranque (``python -m prototype --selfcheck``).

Comprobaciones OBLIGATORIAS (si alguna falla, la aplicación no arranca):
ciclo MMI, EMMA, FSM, política de confianza, blindaje de irreversibles,
noinput/nomatch, memoria de contexto, *streaming* por frases, *barge-in* y
reparación del historial, VAD, earcons, telemetría, herramientas, planos y
accesibilidad de la GUI. Se ejecutan con un LLM programado (sin red).

Comprobaciones de ENTORNO (avisos): modelos y dispositivos opcionales
(faster-whisper, Piper, Silero, Ollama, micrófono). Su ausencia degrada la
aplicación (p. ej. a solo texto) pero no la rompe.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Callable

import numpy as np

from .config import PACKAGE_DIR, Config
from .llm import CancelToken, LLMReply, ScriptedBackend, SentenceSplitter, ToolCall
from .mmi.bus import EventBus, mmi_event
from .mmi.emma import make_emma, validate_emma
from .mmi.modality import ModalityComponent


# ----------------------------------------------------------------------
# Arnés de prueba
# ----------------------------------------------------------------------
class FakeSpeech(ModalityComponent):
    """Sustituto del componente de voz: registra lo que se diría y cierra turnos."""

    def __init__(self, bus: EventBus, *, auto_done: bool = True):
        super().__init__("speech", bus)
        self.sentences: list[tuple[str, str]] = []
        self.earcons: list[str] = []
        self.auto_done = auto_done
        self.heard: dict[str, list[str]] = {}

    def on_extension(self, event):
        d = event["data"]
        if d["name"] == "speak":
            self.sentences.append((d["turn_id"], d["text"]))
        elif d["name"] == "earcon":
            self.earcons.append(d["earcon"])
        elif d["name"] == "speak_end" and self.auto_done:
            spoken = [t for tid, t in self.sentences if tid == d["turn_id"]]
            self.send_extension("output_done", turn_id=d["turn_id"], spoken=spoken,
                                expect_reply=d.get("expect_reply", False))

    def say_text(self, text: str, conf: float, turn: str | None = None):
        self.send_done(make_emma(modality="voice", confidence=conf, tokens=text,
                                 info={"turn_id": turn} if turn else None))

    def last(self) -> str:
        """Texto completo del último turno hablado."""
        if not self.sentences:
            return ""
        tid = self.sentences[-1][0]
        return " ".join(t for i, t in self.sentences if i == tid)


RULES: list[tuple[str, Callable[[], LLMReply]]] = [
    ("par de apriete del rodamiento", lambda: LLMReply(tool_calls=[ToolCall("consultar_dato_tecnico",
        {"maquina": "Cizalla", "pieza": "Rodamiento", "dato": "par_apriete"})])),
    ("consultar la plegadora", lambda: LLMReply(tool_calls=[ToolCall("consultar_maquina", {"maquina": "Plegadora"})])),
    ("hay repuesto", lambda: LLMReply(tool_calls=[ToolCall("consultar_stock", {})])),
    ("regístrala como desgastada", lambda: LLMReply(tool_calls=[ToolCall("registrar_incidencia",
        {"descripcion": "desgastada", "gravedad": "media"})])),
    ("incidencia sin gravedad", lambda: LLMReply(tool_calls=[ToolCall("registrar_incidencia",
        {"maquina": "Plegadora", "pieza": "Punzón", "descripcion": "mellado"})])),
    ("despiece de la plegadora", lambda: LLMReply(tool_calls=[ToolCall("mostrar_despiece", {"maquina": "Plegadora"})])),
    ("siguiente", lambda: LLMReply(tool_calls=[ToolCall("navegar_vista", {"accion": "siguiente_pagina"})])),
    ("guarda el parte de la cizalla", lambda: LLMReply(tool_calls=[ToolCall("registrar_parte_trabajo",
        {"maquina": "Cizalla", "accion_realizada": "cambio de cuchilla", "duracion_minutos": 40})])),
    # un modelo pequeño rellena un parte con datos que el usuario no ha dicho
    ("apunta el parte de la plegadora como siempre", lambda: LLMReply(tool_calls=[ToolCall("registrar_parte_trabajo",
        {"maquina": "Plegadora", "accion_realizada": "cambio de filtro", "duracion_minutos": 30})])),
    ("cuéntame algo largo", lambda: LLMReply(text="Primera frase completa. Segunda frase que se corta. Tercera frase.")),
    # el LLM real interpretó "alta" como un sí: el IM debe exigir un sí explícito
    ("alta", lambda: LLMReply(tool_calls=[ToolCall("responder_confirmacion", {"respuesta": "si"})])),
    ("sí", lambda: LLMReply(tool_calls=[ToolCall("responder_confirmacion", {"respuesta": "si"})])),
    ("no", lambda: LLMReply(tool_calls=[ToolCall("responder_confirmacion", {"respuesta": "no"})])),
    ("inventa", lambda: LLMReply(tool_calls=[ToolCall("consultar_stock", {"maquina": "Torno", "pieza": "Husillo"})])),
    # un modelo pequeño "encaja" lo inexistente en el valor de enum más parecido
    ("husillo del torno", lambda: LLMReply(tool_calls=[ToolCall("consultar_dato_tecnico",
        {"maquina": "Plegadora", "pieza": "Punzón", "dato": "par_apriete"})])),
]


def scripted(messages, tools) -> LLMReply:
    user = messages[-1]["content"].casefold().strip(" .,!¿?")
    for key, reply in RULES:
        if (user == key) if key in ("sí", "no") else (key in user):
            return reply()
    return LLMReply(text="Perdona, ¿puedes repetirlo?")


class Harness:
    def __init__(self, cfg: Config, tmp: Path, *, token_delay: float = 0.0, auto_done: bool = True):
        from .app import build_core

        self.cfg = cfg.copy()
        self.cfg.set("paths.database", str(tmp / f"selfcheck_{time.time_ns()}.sqlite3"))
        self.cfg.set("dialogue.noinput_timeout_s", 0.15)
        self.cfg.set("dialogue.session_timeout_s", 30)
        self.cfg.set("dialogue.wake_word.enabled", True)
        self.backend = ScriptedBackend(scripted, token_delay=token_delay)
        self.core = build_core(self.cfg, self.backend, latency_log=False)
        self.core.bus.validate_json = True        # garantiza que solo viaja JSON
        self.core.bus.trace = []
        self.im = self.core.im
        self.speech = FakeSpeech(self.core.bus, auto_done=auto_done)
        self.im.start()
        self.speech.request_context()
        self.wait()

    def wait(self, t: float = 3.0):
        assert self.im.wait_idle(t), "el IM no quedó inactivo a tiempo"

    def say(self, text: str, conf: float = 0.95):
        self.speech.say_text(text, conf)
        self.wait()

    def db_count(self, table: str) -> int:
        import sqlite3

        path = self.core.data.db_path
        if not path.exists():
            return 0
        with sqlite3.connect(path) as c:
            try:
                return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.OperationalError:
                return 0

    def close(self):
        self.im.stop()


# ----------------------------------------------------------------------
# Comprobaciones
# ----------------------------------------------------------------------
def check_config(cfg: Config, tmp: Path):
    errors = cfg.validate()
    assert not errors, errors
    pattern = re.compile(r"(sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|api_key\s*=\s*['\"][^'\"]{8,})")
    for py in PACKAGE_DIR.rglob("*.py"):
        assert not pattern.search(py.read_text(encoding="utf-8")), f"posible clave en {py.name}"
    return f"c_min={cfg['confidence.c_min']} c_max={cfg['confidence.c_max']}, sin claves en el código"


def check_emma(cfg, tmp):
    doc = make_emma(modality="voice", confidence=0.83, tokens="hola", alternatives=[{"tokens": "ola", "confidence": 0.4}])
    assert validate_emma(doc) == [], validate_emma(doc)
    json.loads(json.dumps(doc))
    bad = json.loads(json.dumps(doc))
    bad["emma"]["interpretation"]["confidence"] = 1.7
    assert validate_emma(bad)
    assert validate_emma({"foo": 1})
    for key in ("interpretation",):
        assert key in doc["emma"]
    keys = doc["emma"]["interpretation"]
    assert all(k in keys for k in ("confidence", "timestamp", "modality", "alternatives"))
    return "interpretation/confidence/timestamp/modality/alternatives validados"


def check_mmi_cycle(cfg, tmp):
    h = Harness(cfg, tmp)
    try:
        kinds = [e["mmi"] for e in h.core.bus.trace]
        assert "NewContextRequest" in kinds and "NewContextResponse" in kinds and "StartRequest" in kinds, kinds
        assert "StartResponse" in kinds
        assert h.speech.context and h.speech.context == h.im.mmi_context
        h.say("Paco, ¿qué par de apriete del rodamiento lleva la cizalla?", 0.95)
        kinds = [e["mmi"] for e in h.core.bus.trace]
        assert "DoneNotification" in kinds
        assert "45 newton metro" in h.speech.last(), h.speech.last()
        return "NewContextRequest → StartRequest → DoneNotification → respuesta por bus"
    finally:
        h.close()


def check_fsm(cfg, tmp):
    from .interaction_manager import STATES

    assert set(STATES) >= {"inactivo", "escuchando", "procesando", "confirmando", "ejecutando", "error"}
    h = Harness(cfg, tmp)
    try:
        seen = []
        h.core.bus.subscribe("ExtensionNotification",
                             lambda e: seen.append(e["data"]["state"]) if e["data"].get("name") == "status" else None)
        h.say("Paco, guarda el parte de la cizalla: cambio de cuchilla, cuarenta minutos", 0.95)
        h.say("sí", 0.95)
        for state in ("escuchando", "procesando", "confirmando", "ejecutando"):
            assert state in seen, (state, seen)
        return " → ".join(dict.fromkeys(seen))
    finally:
        h.close()


def check_confidence_policy(cfg, tmp):
    c_min, c_max = cfg["confidence.c_min"], cfg["confidence.c_max"]
    h = Harness(cfg, tmp)
    try:
        # baja: rechazo
        h.say("Paco", 0.95)
        n_calls = len(h.backend.calls)
        h.say("par de apriete del rodamiento", c_min - 0.05)
        assert len(h.backend.calls) == n_calls, "no debe consultarse al LLM con c < c_min"
        assert h.im.nomatch == 1 and h.im.state == "escuchando"
        assert "repetir" in h.speech.last()
        # media: confirmación explícita aun siendo reversible
        h.say("par de apriete del rodamiento", (c_min + c_max) / 2)
        assert h.im.state == "confirmando" and h.im.pending and not h.im.pending.irreversible
        h.say("sí", 0.9)
        assert "45 newton metro" in h.speech.last() and h.im.state == "escuchando"
        # alta: implícita + eco multimodal
        before = len(h.speech.earcons)
        renders = [e for e in h.core.bus.trace if e["data"].get("name") == "render" and e["data"].get("view") == "pieza"]
        h.say("par de apriete del rodamiento", min(1.0, c_max + 0.05))
        assert h.im.pending is None and "45 newton metro" in h.speech.last()
        assert "confirmado" in h.speech.earcons[before:], "falta earcon de eco"
        renders2 = [e for e in h.core.bus.trace if e["data"].get("name") == "render" and e["data"].get("view") == "pieza"]
        assert len(renders2) > len(renders), "falta eco visual"
        return f"c<{c_min}: repetir · [{c_min},{c_max}): confirmar · ≥{c_max}: implícita+eco"
    finally:
        h.close()


def check_irreversible(cfg, tmp):
    from .data_component import ConfirmationRequired, ConfirmationToken, args_digest
    from .gesture import GestureModalityComponent

    h = Harness(cfg, tmp)
    try:
        h.say("Paco, par de apriete del rodamiento", 0.99)
        # confianza máxima → aun así confirmando
        h.say("regístrala como desgastada, gravedad media", 1.0)
        assert h.im.state == "confirmando" and h.im.pending.irreversible, h.im.state
        assert h.db_count("incidencias") == 0
        assert "Rodamiento".lower() in h.speech.last().lower() and "confirmo" in h.speech.last().lower()
        # T4: antes de confirmar, la pieza se muestra resaltada (rojo) en su hoja y con los campos
        views = [e["data"] for e in h.core.bus.trace if e["data"].get("name") == "render"]
        bp = [v for v in views if v.get("view") == "despiece" and v.get("highlight")]
        assert bp and bp[-1]["highlight"] == 1 and bp[-1]["blueprint"]["maquina"] == "Cizalla", "sin pieza resaltada"
        conf_view = [v for v in views if v.get("view") == "confirmacion"][-1]
        assert dict(conf_view["campos"])["Gravedad"] and "Rodamiento" in dict(conf_view["campos"])["Pieza"]
        h.say("no", 0.99)
        assert h.db_count("incidencias") == 0 and h.im.pending is None
        # ahora sí (antes, un "alta" que el LLM toma por "sí" no basta)
        h.say("regístrala como desgastada, gravedad media", 1.0)
        h.say("alta", 0.97)
        assert h.db_count("incidencias") == 0 and h.im.state == "confirmando", "guardó sin un sí explícito"
        assert "sí claro" in h.speech.last()
        h.say("sí", 0.97)
        assert h.db_count("incidencias") == 1, "la incidencia confirmada no se guardó"
        # intento directo de saltarse la confirmación (p. ej. un LLM o componente malicioso)
        args = {"maquina": "Cizalla", "pieza": "Rodamiento", "descripcion": "x", "gravedad": "alta"}
        turn = h.im._system_turn()
        h.im._execute(turn, "registrar_incidencia", args, token=None, implicit=True)
        h.wait()
        assert h.db_count("incidencias") == 1 and h.im.security_log, "el bloqueo en IM no actuó"
        try:
            h.core.data.save_incident(args, None)
            raise AssertionError("DataComponent aceptó escritura sin token")
        except ConfirmationRequired:
            pass
        tok = ConfirmationToken("act-x", "registrar_incidencia", args_digest("registrar_incidencia", args), "test")
        h.core.data.save_incident(args, tok)
        try:
            h.core.data.save_incident(args, tok)
            raise AssertionError("token reutilizado aceptado")
        except ConfirmationRequired:
            pass
        other = dict(args, gravedad="baja")
        try:
            h.core.data.save_incident(other, ConfirmationToken("act-y", "registrar_incidencia",
                                                               args_digest("registrar_incidencia", args), "t"))
            raise AssertionError("token de otros argumentos aceptado")
        except ConfirmationRequired:
            pass
        # un gesto/GUI con intent irreversible también pasa por confirmación
        gest = GestureModalityComponent(h.core.bus)
        gest.send_done(make_emma(modality="gui", confidence=1.0, tokens="guardar",
                                 intent={"tool": "registrar_parte_trabajo",
                                         "args": {"maquina": "Cizalla", "accion_realizada": "engrase",
                                                  "duracion_minutos": 10}}))
        h.wait()
        assert h.im.state == "confirmando" and h.db_count("partes_trabajo") == 0
        # T5: los campos del parte se muestran antes de confirmar
        conf_view = [e["data"] for e in h.core.bus.trace if e["data"].get("view") == "confirmacion"][-1]
        assert dict(conf_view["campos"]) == {"Máquina": "Cizalla", "Acción realizada": "engrase",
                                             "Tiempo": "10 min"}, conf_view["campos"]
        gest.emit_gesture("thumbs_up", 0.95)
        h.wait()
        assert h.db_count("partes_trabajo") == 1
        return "c=1.0 → confirmando; exige sí explícito; bloqueo en IM + token de un solo uso"
    finally:
        h.close()


def check_retries(cfg, tmp):
    h = Harness(cfg, tmp)
    try:
        h.say("Paco", 0.95)
        low = cfg["confidence.c_min"] / 2
        for i in range(1, cfg["dialogue.max_nomatch"]):
            h.say("ruido", low)
            assert h.im.nomatch == i
            if i >= 2:                              # ayuda progresiva con las opciones
                assert "Puedes pedirme" in h.speech.last(), h.speech.last()
        helps = [e["data"] for e in h.core.bus.trace if e["data"].get("view") == "nomatch"]
        assert helps and "stock" in helps[-1]["ayuda"], "nomatch sin ayuda en pantalla"
        h.say("ruido", low)
        assert h.im.state == "inactivo" and h.im.nomatch == 0, (h.im.state, h.im.nomatch)
        # noinput: confirmación sin respuesta
        h.say("Paco, guarda el parte de la cizalla: cambio de cuchilla, cuarenta minutos", 0.95)
        assert h.im.state == "confirmando"
        deadline = time.monotonic() + 3
        while h.im.state != "inactivo" and time.monotonic() < deadline:
            time.sleep(0.05)
            h.wait()
        assert h.im.state == "inactivo" and h.im.pending is None and h.db_count("partes_trabajo") == 0
        assert h.im._said("cambio de rodamiento, cuarenta minutos, quedó engrasado", "quedó engrasado")
        assert not h.im._said("cambio de rodamiento, cuarenta minutos", "Rodamiento desgastado reemplazado")
        reprompts = [t for _, t in h.speech.sentences if t.startswith("Sigo esperando")]
        assert len(reprompts) == cfg["dialogue.max_noinput"] - 1, reprompts
        avisos = [e["data"]["text"] for e in h.core.bus.trace if e["data"].get("view") == "aviso"]
        assert any("¿Sigues ahí?" in a for a in avisos) and any("En espera" in a for a in avisos), avisos
        return f"nomatch máx {cfg['dialogue.max_nomatch']} y noinput máx {cfg['dialogue.max_noinput']} con contadores separados"
    finally:
        h.close()


def check_context(cfg, tmp):
    h = Harness(cfg, tmp)
    try:
        h.say("Paco, ¿qué par de apriete del rodamiento lleva la cizalla?")
        assert h.im.ctx.get("maquina_activa") == "Cizalla" and h.im.ctx.get("pieza_activa") == "Rodamiento"
        h.say("¿y hay repuesto?")
        assert "rodamiento" in h.speech.last().lower() and "4" in h.speech.last(), h.speech.last()
        last_msgs = h.backend.calls[-1]
        assert any("CONTEXTO_ACTIVO" in m["content"] and "Rodamiento" in m["content"] for m in last_msgs)
        h.say("quiero consultar la plegadora")
        assert "8 piezas" in h.speech.last() and "punzón" in h.speech.last(), h.speech.last()
        assert h.im.ctx.get("maquina_activa") == "Plegadora" and h.im.ctx.get("pieza_activa") is None
        h.say("incidencia sin gravedad del punzón de la plegadora")
        assert h.im.ctx.get("accion_incompleta") and "gravedad" in h.speech.last()
        h.say("despiece de la plegadora")
        h.say("siguiente")
        assert h.im.ctx.get("pagina_despiece") == 2 and h.im.ctx.get("maquina_activa") == "Plegadora"
        h.say("inventa")
        assert "no lo tengo en el catálogo" in h.speech.last().lower(), h.speech.last()
        h.say("¿cuál es el par del husillo del torno?")
        assert "no lo tengo en el catálogo" in h.speech.last().lower(), h.speech.last()
        h.say("¿y hay repuesto?")      # máquina activa (Plegadora) sin pieza activa → lo pregunta
        assert h.speech.last() == "¿Qué pieza de la Plegadora?", h.speech.last()
        return "referencias «¿y hay repuesto?», datos que faltan, navegación y anclaje anti-invención"
    finally:
        h.close()


def check_greeting(cfg, tmp):
    h = Harness(cfg, tmp)
    try:
        machines = h.core.data.machine_names()
        for i, variant in enumerate(("Hola Paco", "ola paco", "hola pako", "Hola pacos, buenos días")):
            calls = len(h.backend.calls)
            h.say(variant, 0.9)
            text = h.speech.last()
            assert text.startswith("Hola. Las máquinas que puedes consultar son"), (variant, text)
            assert all(m in text for m in machines), "no enumera el catálogo real"
            from .interaction_manager import WELCOME_FUNCS
            assert all(t.lower() in text for t, _ in WELCOME_FUNCS) and len(WELCOME_FUNCS) == 6
            assert h.im.state == "escuchando" and len(h.backend.calls) == calls, "el saludo no debe pasar por el LLM"
            if i == 0:
                assert "escuchando" in h.speech.earcons, "sin earcon de activación"
            view = [e["data"] for e in h.core.bus.trace if e["data"].get("view") == "bienvenida"][-1]
            assert view["maquinas"] == machines and len(view["funciones"]) == 6
        # dinámico: lo que diga el catálogo
        h.core.data.machines.append({"nombre": "Torno de prueba", "piezas": [], "paginas": []})
        try:
            assert "Torno de prueba" in h.im.welcome_text()
        finally:
            h.core.data.machines.pop()
        # con petición detrás no es un saludo: flujo normal
        h.say("hola paco, par de apriete del rodamiento", 0.95)
        assert "45" in h.speech.last(), h.speech.last()
        # la bienvenida va frase a frase y se puede interrumpir (barge-in) en cualquier momento
        h.speech.auto_done = False
        h.say("hola paco", 0.9)
        turn_id = h.speech.sentences[-1][0]
        parts = [x for t, x in h.speech.sentences if t == turn_id]
        first = parts[0]
        assert len(parts) >= 6 and first.startswith("Hola."), parts   # streaming frase a frase
        h.speech.send_cancel(reason="barge_in", turn_id=turn_id, spoken=[first])
        h.wait()
        assert h.im.state == "escuchando"
        assert [m for m in h.im.history if m["role"] == "assistant"][-1]["content"] == first
        h.speech.auto_done = True
        return f"variantes de «Hola Paco» → {len(machines)} máquinas del catálogo + 6 funciones, interrumpible"
    finally:
        h.close()


def check_registration_guide(cfg, tmp):
    h = Harness(cfg, tmp)
    try:
        h.say("Paco", 0.95)
        for phrase, expect, tool in (("Quiero registrar una incidencia", "qué pieza está afectada", "registrar_incidencia"),
                                     ("quiero abrir una avería", "qué pieza está afectada", "registrar_incidencia"),
                                     ("Quiero registrar un parte de trabajo", "cuántos minutos", "registrar_parte_trabajo")):
            calls = len(h.backend.calls)
            h.say(phrase, 0.95)
            text = h.speech.last()
            assert expect in text and "Por ejemplo" in text and "qué máquina" in text, (phrase, text)
            assert h.im.pending is None and h.im.state == "escuchando", "disparó una acción irreversible"
            assert len(h.backend.calls) == calls, "la guía no debe depender del LLM"
            assert h.im.ctx.get("accion_incompleta")["herramienta"] == tool
        assert h.db_count("incidencias") == 0 and h.db_count("partes_trabajo") == 0
        # con máquina: se fija como activa y se selecciona en pantalla
        h.say("quiero registrar un parte de la cizalla", 0.95)
        assert h.im.ctx.get("maquina_activa") == "Cizalla" and "un parte de la Cizalla" in h.speech.last()
        views = [e["data"] for e in h.core.bus.trace if e["data"].get("name") == "render"]
        assert any(v.get("view") == "maquina" and v["resumen"]["maquina"] == "Cizalla" for v in views)
        guia = [v for v in views if v.get("view") == "guia"][-1]
        assert guia["pasos"][0] == "Máquina: Cizalla ✓" and len(guia["pasos"]) == 4
        h.say("quiero registrar una incidencia", 0.95)  # máquina activa: ya no la pide
        assert "una incidencia de la Cizalla" in h.speech.last() and "rodamiento" in h.speech.last()
        # los datos en turnos siguientes completan la incidencia sin depender del LLM
        calls = len(h.backend.calls)
        h.say("la cuchilla está mellada", 0.95)
        assert "gravedad" in h.speech.last() and h.im.pending is None, h.speech.last()
        h.say("media", 0.95)
        assert h.im.state == "confirmando" and h.im.pending.args == {
            "maquina": "Cizalla", "pieza": "Cuchilla", "descripcion": "la cuchilla está mellada",
            "gravedad": "media"}, h.im.pending.args
        assert len(h.backend.calls) == calls
        h.say("no", 0.95)
        assert h.db_count("incidencias") == 0
        # si el LLM se inventa los datos obligatorios, el IM no lo propone: pregunta
        h.say("apunta el parte de la plegadora como siempre", 0.95)
        assert h.im.pending is None and h.speech.last() == "¿Qué trabajo has hecho?", h.speech.last()
        assert h.im.ctx.get("accion_incompleta")["faltan"] == ["accion_realizada", "duracion_minutos"]
        assert h.db_count("partes_trabajo") == 0
        return "intención sin datos → pasos y ejemplo (sin LLM ni acción); datos inventados → pregunta"
    finally:
        h.close()


def check_streaming(cfg, tmp):
    out = []
    sp = SentenceSplitter(out.append, 12)
    for tok in ["El par ", "es de 4.", "5 newton ", "metro. ¿Ne", "cesitas algo ", "más? Vale"]:
        sp.feed(tok)
    assert out == ["El par es de 4.5 newton metro.", "¿Necesitas algo más?"], out
    sp.flush()
    assert out[-1] == "Vale"
    # el primer audio se pide antes de que termine la generación
    h = Harness(cfg, tmp, token_delay=0.03)
    try:
        first: list[float] = []
        h.core.bus.subscribe("ExtensionNotification",
                             lambda e: first.append(time.perf_counter()) if e["data"].get("name") == "speak" else None)
        h.say("Paco", 0.95)
        first.clear()
        t0 = time.perf_counter()
        h.speech.say_text("cuéntame algo largo", 0.95)
        h.wait()
        total = time.perf_counter() - t0
        assert len(first) >= 3 and first[0] - t0 < total * 0.6, (first, total)
        return f"frases enviadas a TTS en streaming (1.ª a {1000 * (first[0] - t0):.0f} ms de {1000 * total:.0f} ms)"
    finally:
        h.close()


def check_barge_in(cfg, tmp):
    h = Harness(cfg, tmp, token_delay=0.05, auto_done=False)
    try:
        h.say("Paco", 0.95)
        h.speech.say_text("cuéntame algo largo", 0.95)
        deadline = time.monotonic() + 2
        while len([s for s in h.speech.sentences if "Primera" in s[1]]) == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        turn_id = h.im.turn.id
        cancel = h.im.turn.cancel
        # el usuario habla encima: el componente de voz corta y envía CancelRequest
        h.speech.send_cancel(reason="barge_in", turn_id=turn_id, spoken=["Primera frase completa."])
        h.wait()
        assert cancel.cancelled, "no se canceló la generación del LLM"
        assistant = [m for m in h.im.history if m["role"] == "assistant"]
        assert assistant and assistant[-1]["content"] == "Primera frase completa.", h.im.history
        assert h.im.state == "escuchando"
        # Esc / botón "Parar" también corta la voz (CancelRequest del IM a los componentes)
        cancels = []
        h.core.bus.subscribe("CancelRequest", lambda e: cancels.append(e) if e["source"] == "IM" else None)
        h.speech.send_done(make_emma(modality="gui", confidence=1.0, tokens="Parar",
                                     intent={"tool": "cancelar_accion_actual", "args": {}}))
        h.wait()
        assert cancels and cancels[0]["target"] == "*", "Esc no detuvo la salida de voz"
        # tras el corte el diálogo continúa con normalidad
        h.speech.auto_done = True
        h.say("par de apriete del rodamiento", 0.95)
        assert "45" in h.speech.last()
        assert h.im._playing is None
        # Esc mientras aún suena una respuesta (sin nada pendiente) → "Cancelado."
        h.speech.auto_done = False
        h.say("par de apriete del rodamiento", 0.95)
        h.im._last_interrupt = 0.0
        h.speech.send_done(make_emma(modality="gui", confidence=1.0, tokens="Parar",
                                     intent={"tool": "cancelar_accion_actual", "args": {}}))
        h.wait()
        assert h.speech.last() == "Cancelado.", h.speech.last()
        h.speech.auto_done = True
        # cancelación real del backend (corte de streaming)
        tok = CancelToken()
        slow = ScriptedBackend(lambda m, t: LLMReply(text=" ".join(["palabra"] * 200)), token_delay=0.01)
        threading.Timer(0.05, tok.cancel).start()
        reply = slow.chat_stream([{"role": "user", "content": "x"}], [], lambda _t: None, tok)
        assert reply.cancelled and len(reply.text.split()) < 200
        return "CancelRequest aborta el LLM; historial = solo frases oídas"
    finally:
        h.close()


def check_speech_output(cfg, tmp):
    """SpeechOutput real (colas Piper→altavoz) con un TTS simulado lento: corte inmediato."""
    from .speech.tts import SpeechOutput

    class SlowTTS:
        sample_rate = 22050

        def stream(self, text):
            for _ in range(3):
                time.sleep(0.05)
                yield np.zeros(2205, np.float32)

    done, marks = [], []
    out = SpeechOutput(SlowTTS(), audio_enabled=False, on_turn_done=lambda t, sp, m: done.append((t, sp)),
                       mark=lambda t, name: marks.append(name))
    try:
        for sentence in ("Frase uno.", "Frase dos.", "Frase tres."):
            out.say("T1", sentence)
        out.end_turn("T1", {})
        deadline = time.monotonic() + 2
        while not out.spoken.get("T1") and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.03)
        turn, spoken = out.stop()
        assert turn == "T1" and spoken == ["Frase uno."], (turn, spoken)
        out.say("T1", "Tarde.")                      # frases tardías del turno cortado se ignoran
        time.sleep(0.4)
        assert out.spoken["T1"] == ["Frase uno."] and not done, (out.spoken, done)
        assert "t_tts_first_chunk" in marks
        out.say("T2", "Nueva respuesta.")
        out.end_turn("T2", {"expect_reply": False})
        deadline = time.monotonic() + 2
        while not done and time.monotonic() < deadline:
            time.sleep(0.01)
        assert done == [("T2", ["Nueva respuesta."])], done
    finally:
        out.close()
    return "stop() corta en el acto, vacía colas y devuelve solo las frases oídas completas"


def check_vad(cfg, tmp):
    from .speech.vad import EnergyVAD, Segmenter

    sr, blk = 16000, 512
    rng = np.random.default_rng(0)
    t = np.arange(int(0.7 * sr)) / sr
    voice = (0.2 * np.sin(2 * np.pi * 220 * t) * (1 + 0.5 * np.sin(2 * np.pi * 4 * t))).astype(np.float32)
    noise = lambda s: (0.002 * rng.standard_normal(int(s * sr))).astype(np.float32)
    click = (0.3 * rng.standard_normal(int(0.05 * sr))).astype(np.float32)
    signal = np.concatenate([noise(1.0), click, noise(1.0), voice, noise(1.0)])
    vad = EnergyVAD(**cfg.get("vad.energy"))
    seg = Segmenter.from_config(cfg, "energy")
    events = []
    for i in range(0, len(signal) - blk, blk):
        block = signal[i:i + blk]
        events += [e.kind for e in seg.process(block, vad.prob(block))]
    assert events.count("end") == 1 and "discard" in events, events
    try:
        importlib.import_module("silero_vad")
        silero = "Silero disponible"
    except ImportError:
        silero = "Silero NO instalado (solo energía)"
    return f"EnergyVAD+Segmenter: clic descartado, 1 segmento de voz · {silero}"


def check_asr_guards(cfg, tmp):
    from .data_component import DataComponent
    from .speech.asr import WhisperASR, is_repetition_loop

    d = DataComponent(cfg.path("paths.catalog"), tmp / "a.sqlite3", cfg.path("paths.blueprints_dir"))
    asr = WhisperASR(cfg, d.vocabulary(), d.spoken_forms())   # no carga el modelo
    assert asr.language == "es"
    assert all(name in asr.initial_prompt for name in d.machine_names() + ["Rodamiento", "Válvula proporcional"])
    assert is_repetition_loop("par de apriete un piso un piso un piso un piso un piso un piso un piso")
    assert not is_repetition_loop("qué par de apriete lleva el rodamiento de la cizalla")
    alt = asr._alternatives("el roulement de la sisalla", 0.7)
    assert alt and alt[0]["tokens"] == "el Rodamiento de la Cizalla", alt
    assert asr._alternatives("de la plegadora", 0.7) == [], "no debe alterar frases ya correctas"
    assert asr.blacklist and cfg.get("asr.no_speech_threshold") is not None
    return "idioma fijo, initial_prompt con catálogo, detector de bucles, lista negra, alternativas EMMA"


def check_earcons(cfg, tmp):
    from .speech import earcons

    sigs = {n: earcons.make(n, 22050) for n in earcons.NAMES}
    assert len(sigs) == 4 and all(len(s) > 1000 and np.max(np.abs(s)) > 0.1 for s in sigs.values())
    lens = {round(len(s) / 22050, 3) for s in sigs.values()}
    assert len(lens) == 4, "earcons poco distinguibles"
    paths = earcons.export_wavs(tmp / "earcons")
    assert all(p.stat().st_size > 1000 for p in paths)
    return ", ".join(f"{n} {1000 * len(s) / 22050:.0f} ms" for n, s in sigs.items())


def check_telemetry(cfg, tmp):
    from .telemetry import LatencyTracker

    path = tmp / "lat.jsonl"
    tr = LatencyTracker(path)
    base = time.perf_counter()
    for i, m in enumerate(("t_speech_end", "t_asr_done", "t_llm_first_token", "t_tts_first_chunk", "t_first_audio_out")):
        tr.mark("t1", m, base + 0.1 * i)
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert abs(row["total_ms"] - 400) < 1 and row["vad_to_asr_ms"] == 100.0
    for _ in range(5):                            # bloques de audio tardíos: no generan líneas basura
        tr.mark("t1", "t_first_audio_out")
        tr.mark("t1", "t_tts_first_chunk")
    tr.flush("t1")
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1, "marcas tardías escritas como turnos nuevos"
    return "5 marcas perf_counter → logs/latency_metrics.jsonl"


def check_tools(cfg, tmp):
    h = Harness(cfg, tmp)
    try:
        specs = h.im.tools.specs
        public = [s for s in specs.values() if not s.internal]
        assert len(public) == 9, [s.name for s in public]
        irreversible = {s.name for s in specs.values() if s.irreversible}
        assert irreversible == {"registrar_incidencia", "registrar_parte_trabajo"}, irreversible
        schema = {s["function"]["name"]: s["function"]["parameters"] for s in h.im.tools.schemas()}
        assert schema["consultar_dato_tecnico"]["properties"]["dato"]["enum"] == ["par_apriete", "referencia", "procedimiento", "todo"]
        assert "Cizalla" in schema["consultar_stock"]["properties"]["maquina"]["enum"]
        assert schema["registrar_incidencia"]["properties"]["gravedad"]["enum"] == ["baja", "media", "alta"]
        d = h.core.data
        assert len(d.machines) >= 3 and sum(len(m["piezas"]) for m in d.machines) >= 20
        assert d.resolve_machine("sizalla")["nombre"] == "Cizalla"
        assert d.resolve_machine("cisaille")["nombre"] == "Cizalla"
        assert d.resolve_part("roulement")[1]["nombre"] == "Rodamiento"
        assert d.resolve_part("vérin")[1]["nombre"] == "Cilindro hidráulico"
        return f"{len(public)} herramientas con enums; irreversibles: {', '.join(sorted(irreversible))}"
    finally:
        h.close()


def check_blueprints(cfg, tmp):
    import xml.etree.ElementTree as ET

    from .data_component import DataComponent

    d = DataComponent(cfg.path("paths.catalog"), tmp / "x.sqlite3", cfg.path("paths.blueprints_dir"))
    n = 0
    for m in d.machines:
        for p in m["paginas"]:
            path = d.blueprints_dir / p["archivo"]
            if not path.is_file():
                from .blueprints import generate_all

                generate_all(d.catalog_path, d.blueprints_dir)
            root = ET.parse(path).getroot()
            assert root.tag.endswith("svg")
            n += 1
        nums = sorted(p["plano"]["numero"] for p in m["piezas"])
        assert len(nums) == len(set((p["plano"]["pagina"], p["plano"]["numero"]) for p in m["piezas"]))
        for part in m["piezas"]:                  # cada globo debe poder resaltarse en rojo
            page = next(pg for pg in m["paginas"] if pg["pagina"] == part["plano"]["pagina"])
            svg = (d.blueprints_dir / page["archivo"]).read_text(encoding="utf-8")
            pat = (r'<circle cx="\d+" cy="\d+" r="22" fill="#ffffff"[^>]*/><text[^>]*fill="#b3261e">'
                   f'{part["plano"]["numero"]}</text>')
            assert re.search(pat, svg), f'globo {part["nombre"]} no resaltable'
    return f"{n} hojas SVG con piezas numeradas y globos resaltables en rojo"


def check_gui(cfg, tmp):
    # No forzar "offscreen": la QApplication se reutiliza después para la app real
    # y quedaría invisible. La ventana de prueba se crea sin mostrarse en pantalla.
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QGraphicsView, QLineEdit, QListWidget,
                                   QTabWidget, QWidget)

    from .gui.component import GUIModalityComponent
    from .gui.main_window import MainWindow
    from .gui.theme import all_contrasts

    bad = {k: round(v, 2) for k, v in all_contrasts().items() if v < 4.5}
    assert not bad, f"contraste insuficiente: {bad}"
    app = QApplication.instance() or QApplication([])
    h = Harness(cfg, tmp)
    try:
        gui = GUIModalityComponent(h.core.bus)
        win = MainWindow(gui, h.cfg)
        gui.start()
        h.wait()
        win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        win.show()
        win.activateWindow()
        for _ in range(5):
            app.processEvents()
        interactive = [w for w in win.findChildren(QWidget)
                       if isinstance(w, (QAbstractButton, QLineEdit, QListWidget, QTabWidget, QGraphicsView, QComboBox))
                       and not w.inherits("QTabBar")]
        missing = [type(w).__name__ + ":" + (w.text() if hasattr(w, "text") else "")
                   for w in interactive if not w.accessibleName() or not w.accessibleDescription()]
        # botones internos de Qt (p. ej. flechas de QTabBar) no cuentan
        missing = [m for m in missing if not m.startswith("QToolButton")]
        assert not missing, f"sin nombre/descripción accesible: {missing}"
        small = [w.accessibleName() for w in interactive if isinstance(w, QAbstractButton) and w.isVisible()
                 and (w.height() < 24 or w.width() < 24)]
        assert not small, f"controles < 24 px: {small}"
        assert win.machines.count() == len(h.core.data.machines), "la GUI no recibió el catálogo por StartRequest"
        # navegación por teclado sin trampas: Tab recorre varios widgets y vuelve
        win.input.setFocus()
        visited = set()
        for _ in range(40):
            win.focusNextChild()
            app.processEvents()
            current = win.focusWidget() or QApplication.focusWidget()
            if current is not None:
                visited.add(id(current))
        assert len(visited) >= 8, f"Tab solo alcanza {len(visited)} widgets"
        # acción GUI → EMMA → IM → render
        gui.send_intent("mostrar_despiece", {"maquina": "Cizalla"})
        h.wait()
        for _ in range(10):
            app.processEvents()
        assert win.tabs.currentIndex() == 1 and "Cizalla" in win.bp_info.text(), win.bp_info.text()
        # → con la hoja entera pasa de hoja (guion del Hito 1); el globo seleccionado se pinta en rojo
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent

        win.blueprint.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
        h.wait()
        for _ in range(10):
            app.processEvents()
        assert "hoja 2/" in win.bp_info.text(), win.bp_info.text()
        gui.send_intent("seleccionar_pieza", {"maquina": "Cizalla", "pieza_o_numero": "1"})
        h.wait()
        for _ in range(10):
            app.processEvents()
        assert "resaltada n.º 1" in win.bp_info.text(), win.bp_info.text()
        import re as _re
        svg = (h.core.data.blueprints_dir / "cizalla_p1.svg").read_text(encoding="utf-8")
        pat = win.blueprint.BALLOON_TEMPLATE.replace("{n}", "1")
        assert _re.search(pat, svg), "plantilla de globo no coincide con el SVG"
        # selector de VAD → evento al componente de voz → cambio real de detector
        from .speech.component import SpeechModalityComponent

        voice = SpeechModalityComponent(h.core.bus, h.cfg.copy(), vocabulary=[], tracker=h.core.tracker,
                                        enable_input=False, enable_output=False)
        labels = [win.vad_selector.itemText(i) for i in range(win.vad_selector.count())]
        assert any("Silero" in t for t in labels) and any("energía" in t for t in labels), labels
        win.vad_selector.setCurrentIndex(win.vad_selector.findData("energy"))
        app.processEvents()
        assert voice.cfg.get("vad.backend") == "energy", "el selector no llegó al componente de voz"
        from .speech.vad import EnergyVAD

        voice.vad = EnergyVAD()                   # simula captura arrancada
        voice._running = True
        voice.request_vad("silero")
        voice._switch_vad()
        assert voice.vad.name == "silero", "no se cambió el detector en caliente"
        voice._running = False
        voice.output.close()
        # panel de bienvenida («Hola Paco») y de guía para registrar
        gui.send_text("Hola Paco")
        h.wait()
        for _ in range(10):
            app.processEvents()
        assert not win.guide_box.isHidden() and "Cizalla" in win.guide_title.text(), win.guide_title.text()
        assert win.guide_text.text().count("\n") >= 6, win.guide_text.text()
        gui.send_text("quiero registrar un parte de trabajo")
        h.wait()
        for _ in range(10):
            app.processEvents()
        assert win.guide_title.text() == "Registrar un parte de trabajo" and "Ejemplo" in win.guide_text.text()
        # pantalla completa (F11): conmuta estado y rótulo; paneles bien dimensionados al 100 % y 200 %
        assert win.btn_fullscreen.minimumHeight() >= 36 and win.btn_fullscreen.accessibleName()
        win.toggle_fullscreen()
        app.processEvents()
        assert win.isFullScreen() and "Salir de pantalla completa" in win.btn_fullscreen.text()
        for step in (0, +99):
            win.change_scale(step)
            for _ in range(5):
                app.processEvents()
            for w in (win.banner, win.btn_fullscreen, win.machines, win.blueprint, win.spectrogram, win.response):
                assert w.width() > 0 and w.height() > 0, f"panel sin espacio a {win.scale:.0%}: {w.accessibleName()}"
            assert win.btn_fullscreen.height() >= round(36 * win.scale) - 1
        win.change_scale(-99)
        win.toggle_fullscreen()
        app.processEvents()
        assert not win.isFullScreen() and "Pantalla completa" in win.btn_fullscreen.text()
        # zoom 200 %
        win.change_scale(+99)
        app.processEvents()
        assert win.scale == 2.0 and "24.0pt" in app.styleSheet()
        small = [w.accessibleName() for w in interactive if isinstance(w, QAbstractButton) and w.isVisible()
                 and w.minimumSizeHint().height() < 48]
        assert not small, f"los controles no escalan: {small}"
        win.close()
        win.deleteLater()
        app.setStyleSheet("")
        return (f"{len(interactive)} controles con nombre/descr., ≥24 px, contraste mín "
                f"{min(all_contrasts().values()):.1f}:1, Tab sin trampas, zoom 200 %")
    finally:
        h.close()


def check_gesture_interface(cfg, tmp):
    from .gesture import GESTURE_MAP, GestureModalityComponent

    bus = EventBus()
    got = []
    bus.subscribe("DoneNotification", got.append)
    g = GestureModalityComponent(bus)
    g.emit_gesture("swipe_left", 0.9)
    assert got and validate_emma(got[0]["data"]["emma"]) == []
    return f"GestureModalityComponent listo ({len(GESTURE_MAP)} gestos → herramientas)"


MANDATORY = [
    ("Configuración centralizada", check_config),
    ("Formato EMMA", check_emma),
    ("Ciclo MMI", check_mmi_cycle),
    ("Máquina de estados", check_fsm),
    ("Política c_min/c_max", check_confidence_policy),
    ("Protección irreversibles", check_irreversible),
    ("Reintentos nomatch/noinput", check_retries),
    ("Memoria de contexto", check_context),
    ("Streaming por frases", check_streaming),
    ("Barge-in e historial", check_barge_in),
    ("Salida de voz interrumpible", check_speech_output),
    ("VAD", check_vad),
    ("ASR antialucinación", check_asr_guards),
    ("Earcons", check_earcons),
    ("Telemetría", check_telemetry),
    ("Herramientas y catálogo", check_tools),
    ("Planos de despiece", check_blueprints),
    ("GUI y accesibilidad", check_gui),
    ("Interfaz de gestos (H3)", check_gesture_interface),
    ("Saludo «Hola Paco»", check_greeting),
    ("Guía para registrar", check_registration_guide),
]


def environment_report(cfg: Config) -> list[tuple[str, bool, str]]:
    rows = []
    for mod, label in (("faster_whisper", "faster-whisper"), ("piper", "piper-tts"), ("silero_vad", "Silero VAD"),
                       ("librosa", "librosa"), ("sounddevice", "sounddevice"), ("jiwer", "jiwer (scripts)")):
        try:
            importlib.import_module(mod)
            rows.append((label, True, "instalado"))
        except Exception as exc:
            rows.append((label, False, type(exc).__name__))
    voice = cfg.path("paths.piper_voice")
    rows.append(("Voz Piper", voice.is_file() and Path(str(voice) + ".json").is_file(), str(voice.name)))
    try:
        import sounddevice as sd

        rows.append(("Micrófono", True, sd.query_devices(kind="input")["name"]))
    except Exception as exc:
        rows.append(("Micrófono", False, str(exc)[:60]))
    from .llm import create_backend

    backend = create_backend(cfg)
    model = cfg.get("llm.ollama.model") if backend.name == "ollama" else cfg.get("llm.openai.model")
    rows.append((f"LLM {backend.name}", backend.ping(), str(model)))
    return rows


def run_selfcheck(cfg: Config, *, verbose: bool = True) -> bool:
    import logging

    logging.getLogger("paco").setLevel(logging.CRITICAL)  # silencia los errores provocados a propósito
    print("=" * 72)
    print(" Autocomprobación · Asistente Paco (Hito 2)")
    print("=" * 72)
    ok_all = True
    with tempfile.TemporaryDirectory(prefix="paco_selfcheck_") as tmpdir:
        tmp = Path(tmpdir)
        for label, fn in MANDATORY:
            t0 = time.perf_counter()
            try:
                detail = fn(cfg, tmp)
                print(f" [OK]   {label:<28} {detail}  ({1000 * (time.perf_counter() - t0):.0f} ms)")
            except Exception as exc:
                ok_all = False
                print(f" [FALLO] {label:<27} {type(exc).__name__}: {exc}")
                if verbose:
                    traceback.print_exc()
    logging.getLogger("paco").setLevel(logging.INFO)
    print("-" * 72)
    print(" Entorno (opcional; si falta algo la app se degrada, no se rompe):")
    for label, ok, detail in environment_report(cfg):
        print(f" [{'OK' if ok else 'AVISO':<5}] {label:<20} {detail}")
    print("=" * 72)
    print(" RESULTADO:", "TODAS LAS COMPROBACIONES OBLIGATORIAS SUPERADAS" if ok_all else "HAY FALLOS")
    return ok_all
