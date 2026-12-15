"""InteractionManager (W3C MMI): máquina de estados, política de confianza y diálogo.

Funciona como un *actor*: todos los eventos del bus y los resultados internos
(LLM, temporizadores) se encolan en un buzón y se procesan en un único hilo,
así el estado nunca se toca desde dos hilos a la vez y la GUI nunca se bloquea.

Política de confianza (``c`` = confianza EMMA de la entrada):

* ``c < c_min``            → *nomatch*: no se ejecuta nada, se pide repetir.
* ``c_min <= c < c_max``   → estado ``confirmando`` con pregunta explícita.
* ``c >= c_max``           → confirmación implícita + eco multimodal
                              (pantalla + earcon) …
* … **excepto** herramientas ``irreversible=True``, que SIEMPRE pasan por
  ``confirmando``. Esta regla está en :meth:`_dispatch_tool` y en
  :meth:`_execute` (código, no prompt) y además el DataComponent exige un
  ``ConfirmationToken`` que solo :meth:`_confirm_pending` emite.
"""

from __future__ import annotations

import difflib
import itertools
import logging
import queue
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from transitions import Machine, MachineError

from .context import DialogContext
from .data_component import ConfirmationRequired, ConfirmationToken, DataComponent, args_digest, normalize
from .llm import CancelToken, LLMError, LLMReply, SentenceSplitter
from .mmi.bus import EventBus, extension, mmi_event
from .mmi.emma import interpretation, validate_emma
from .telemetry import LatencyTracker
from .tools import ToolExecutor, ValidationError

log = logging.getLogger("paco.im")

STATES = ["inactivo", "escuchando", "procesando", "confirmando", "ejecutando", "error"]
TRANSITIONS = [
    # trigger,            origen,                                              destino
    ("activar",            "inactivo",                                          "escuchando"),
    ("entrada",            ["escuchando", "confirmando"],                       "procesando"),
    ("pedir_confirmacion", ["procesando", "confirmando"],                       "confirmando"),
    ("ejecutar",           ["procesando", "confirmando"],                       "ejecutando"),
    ("responder",          ["procesando", "ejecutando", "confirmando"],         "escuchando"),
    ("reintentar",         ["procesando", "escuchando"],                        "escuchando"),
    ("cancelar",           ["escuchando", "procesando", "confirmando", "ejecutando"], "escuchando"),
    ("fallar",             ["escuchando", "procesando", "confirmando", "ejecutando"], "error"),
    ("recuperar",          "error",                                             "inactivo"),
    ("desactivar",         ["escuchando", "confirmando", "procesando"],         "inactivo"),
]

# Vía rápida SOLO para responder a una confirmación pendiente con frases
# cortas inequívocas ("sí, vale", "no, espera, déjalo"). Cualquier otra cosa
# (correcciones, preguntas) va al LLM. Ahorra una llamada al LLM (~segundos).
YES = {"si", "vale", "dale", "venga", "confirmo", "confirmado", "adelante", "correcto", "oui", "ok", "okey",
       "claro", "hazlo", "guardalo", "registralo", "perfecto", "exacto", "afirmativo", "d", "accord"}
NO = {"no", "non", "cancela", "cancelar", "cancelalo", "espera", "dejalo", "olvidalo", "negativo", "para", "nada"}
# --- «Hola Paco»: saludo + bienvenida con el catálogo real y las 6 tareas ----------------
GREETING_EXTRA = {"hola", "ola", "hey", "buenos", "buenas", "dias", "tardes", "noches", "tal", "como", "estas",
                  "saludos", "que"}
WELCOME_FUNCS = [  # (título en pantalla, explicación hablada y en pantalla) · T1…T6
    ("Consultar datos técnicos y stock",
     "pregúntame pares de apriete, referencias, procedimientos o repuestos en almacén"),
    ("Mostrar despieces y procedimientos", "abro los planos y los procedimientos en pantalla"),
    ("Navegar por los planos", "paso de hoja, hago zoom o desplazo la vista"),
    ("Registrar incidencias", "marco en rojo la pieza averiada en el plano y la guardo cuando me lo confirmes"),
    ("Dictar partes de trabajo", "apunto la reparación y los minutos, y lo guardo tras confirmar los datos"),
    ("Cancelar o corregir", "interrúmpeme cuando quieras para pararme o cambiar algo"),
]
ORDINALS = ["Uno", "Dos", "Tres", "Cuatro", "Cinco", "Seis"]

# --- Intención general de registrar SIN datos («quiero registrar una incidencia») -----------
REG_VERBS = {"registrar", "registra", "registrame", "abrir", "abre", "abreme", "apuntar", "apunta", "apuntame",
             "crear", "crea", "meter", "mete", "hacer", "haz", "hazme", "poner", "pon", "anotar", "anota",
             "rellenar", "levantar", "guardar", "guarda", "dictar", "empezar", "iniciar", "quiero", "quisiera",
             "necesito", "gustaria"}
REG_GLUE = {"me", "nos", "voy", "vamos", "puedes", "podrias", "a", "una", "un", "nueva", "nuevo", "otra", "otro",
            "de", "del", "en", "para", "la", "el", "al", "sobre", "con", "trabajo", "oye", "hola", "paco"}
INCIDENT_WORDS = {"incidencia", "incidencias", "incidente", "averia", "averias"}
REPORT_WORDS = {"parte", "partes"}

# --- Anclaje de datos de registros irreversibles: ¿lo ha dicho el usuario? ------------------
SEVERITY_CUES = {"baja", "bajo", "media", "medio", "alta", "alto", "urgente", "urgencia", "peligro", "peligroso",
                 "parada", "parado", "leve", "poco", "poca", "grave", "critica", "critico", "importante",
                 "serio", "seria", "menor", "mayor", "gravedad"}
NUMBER_WORDS = {"dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
                "catorce", "quince", "dieciseis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veinticinco",
                "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa", "cien", "ciento",
                "hora", "horas", "cuarto", "minuto", "minutos"}
SEVERITY_MAP = {**{w: "alta" for w in ("alta", "alto", "urgente", "urgencia", "peligro", "peligroso", "parada",
                                        "parado", "grave", "critica", "critico", "importante", "serio", "seria", "mayor")},
                **{w: "baja" for w in ("baja", "bajo", "leve", "poco", "poca", "menor")},
                **{w: "media" for w in ("media", "medio")}}
QUERY_WORDS = {"que", "cual", "cuanto", "cuanta", "cuantos", "cuantas", "como", "donde", "par", "referencia", "stock",
               "repuesto", "repuestos", "quedan", "hay", "despiece", "plano", "ensename", "muestrame", "procedimiento"}
GENERIC_WORDS = {"pieza", "piezas", "incidencia", "averia", "parte", "trabajo", "registro", "maquina"}

NOMATCH_HELP = ("Puedes pedir: un dato de una pieza (par, referencia, procedimiento), el stock, "
                "qué piezas tiene una máquina, un despiece (hoja, zoom), una incidencia o un parte de trabajo.")
FILLER = {"paco", "pues", "eh", "oye", "a", "ver", "por", "favor", "lo", "eso", "es", "mejor", "que", "si", "ya",
          "bueno", "mm", "vale", "merci", "gracias"}


def has_explicit_yes(text: str) -> bool:
    """La frase contiene una afirmación explícita y ninguna negación."""
    words = set(normalize(text).split())
    return bool(words & YES) and not words & NO


def quick_yes_no(text: str) -> str | None:
    words = normalize(text).split()
    if not words or len(words) > 5:
        return None
    if not set(words) <= YES | NO | FILLER:
        return None
    has_yes, has_no = bool(set(words) & (YES - {"vale"})) or "vale" in words, bool(set(words) & NO)
    if has_no and not (set(words) & (YES - {"vale", "si"})):
        return "no"
    if has_yes and not has_no:
        return "si"
    return None


@dataclass
class PendingAction:
    id: str
    tool: str
    args: dict[str, Any]
    irreversible: bool
    reason: str
    prompt: str
    created: float = field(default_factory=time.monotonic)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "herramienta": self.tool, "argumentos": self.args,
                "irreversible": self.irreversible, "motivo": self.reason}


@dataclass
class Turn:
    id: str
    text: str
    confidence: float
    modality: str
    cancel: CancelToken = field(default_factory=CancelToken)
    said: list[str] = field(default_factory=list)
    seq: itertools.count = field(default_factory=itertools.count)
    history_msg: dict[str, Any] | None = None
    tool_call: tuple[str, dict[str, Any]] | None = None
    expect_reply: bool = False
    closed: bool = False


class InteractionManager:
    NAME = "IM"

    def __init__(self, cfg, bus: EventBus, data: DataComponent, backend, tracker: LatencyTracker | None = None,
                 *, system_prompt: str):
        self.cfg = cfg
        self.bus = bus
        self.data = data
        self.backend = backend
        self.tracker = tracker or LatencyTracker(None)
        self.ctx = DialogContext()
        self.tools = ToolExecutor(data, self.ctx)
        self.system_prompt = system_prompt.replace("{catalogo}", data.catalog_for_prompt())
        self.c_min = float(cfg["confidence.c_min"])
        self.c_max = float(cfg["confidence.c_max"])
        self.max_nomatch = int(cfg["dialogue.max_nomatch"])
        self.max_noinput = int(cfg["dialogue.max_noinput"])
        self.noinput_timeout = float(cfg["dialogue.noinput_timeout_s"])
        self.session_timeout = float(cfg["dialogue.session_timeout_s"])
        self.history_max = int(cfg.get("dialogue.history_max_messages", 12))
        self.wake_enabled = bool(cfg.get("dialogue.wake_word.enabled", True))
        self.wake_phrases = [normalize(p) for p in cfg.get("dialogue.wake_word.phrases", ["paco"])]
        self.wake_ratio = float(cfg.get("dialogue.wake_word.fuzzy_ratio", 0.8))

        self.nomatch = 0
        self.noinput = 0
        self.pending: PendingAction | None = None
        self.turn: Turn | None = None
        self.history: list[dict[str, str]] = []
        self.mmi_context: str | None = None
        self.components: set[str] = set()
        self.security_log: list[dict[str, Any]] = []

        self._inbox: queue.Queue = queue.Queue()
        self._busy = 0
        self._idle = threading.Condition()
        self._timer: threading.Timer | None = None
        self._timer_gen = itertools.count()
        self._timer_current = -1
        self._thread: threading.Thread | None = None
        self._running = False
        self._last_interrupt = 0.0
        self._playing: str | None = None            # turno cuya voz aún no ha terminado de sonar
        self._recent_user: deque[str] = deque(maxlen=3)   # últimas frases del usuario (anclaje de datos)

        self.machine = Machine(model=self, states=STATES, initial="inactivo", auto_transitions=False,
                               after_state_change="_publish_status", ignore_invalid_triggers=False)
        for trigger, source, dest in TRANSITIONS:
            self.machine.add_transition(trigger, source, dest)

        for kind in ("NewContextRequest", "DoneNotification", "CancelRequest", "CancelResponse",
                     "StartResponse", "ExtensionNotification", "StatusRequest"):
            bus.subscribe(kind, self._enqueue_event)

    # ==================================================================
    # Actor: buzón y bucle
    # ==================================================================
    def start(self) -> None:
        if self._thread is None:
            self._running = True
            self._thread = threading.Thread(target=self._loop, name="InteractionManager", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._cancel_timer()
        if self.turn:
            self.turn.cancel.cancel()
        self._inbox.put(("stop", None))
        if self._thread:
            self._thread.join(timeout=2)

    def _post(self, kind: str, payload: Any) -> None:
        with self._idle:
            self._busy += 1
        self._inbox.put((kind, payload))

    def _enqueue_event(self, event: dict[str, Any]) -> None:
        if event.get("target") in (self.NAME, "*") and event.get("source") != self.NAME:
            self._post("mmi", event)

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Espera a que el buzón quede vacío (útil en pruebas)."""
        deadline = time.monotonic() + timeout
        with self._idle:
            while self._busy > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._idle.wait(left)
        return True

    def _loop(self) -> None:
        while self._running:
            kind, payload = self._inbox.get()
            if kind == "stop":
                break
            try:
                self._handle(kind, payload)
            except Exception:
                log.exception("Error procesando %s", kind)
            finally:
                with self._idle:
                    self._busy -= 1
                    self._idle.notify_all()

    def _handle(self, kind: str, payload: Any) -> None:
        if kind == "mmi":
            handler = getattr(self, f"_on_{payload['mmi']}", None)
            if handler:
                handler(payload)
        elif kind == "llm_done":
            self._on_llm_done(*payload)
        elif kind == "llm_error":
            self._on_llm_error(*payload)
        elif kind == "timer":
            self._on_timer(*payload)

    # ==================================================================
    # Utilidades FSM / publicación
    # ==================================================================
    def _fire(self, trigger: str) -> bool:
        try:
            getattr(self, trigger)()
            return True
        except MachineError as exc:
            log.debug("Transición %s no válida desde %s: %s", trigger, self.state, exc)
            return False

    def _publish_status(self, *_: Any) -> None:
        self.bus.publish(extension("status", source=self.NAME, target="*", context=self.mmi_context,
                                   state=self.state, nomatch=self.nomatch, noinput=self.noinput,
                                   pending=self.pending.public() if self.pending else None,
                                   contexto=self.ctx.snapshot()))

    def _earcon(self, name: str) -> None:
        self.bus.publish(extension("earcon", source=self.NAME, target="*", context=self.mmi_context, earcon=name))

    def _render(self, view: dict[str, Any]) -> None:
        self.bus.publish(extension("render", source=self.NAME, target="*", context=self.mmi_context, **view))

    def _speak_sentence(self, turn: Turn, sentence: str) -> None:
        if turn.cancel.cancelled:
            return
        turn.said.append(sentence)
        self.bus.publish(extension("speak", source=self.NAME, target="*", context=self.mmi_context,
                                   turn_id=turn.id, seq=next(turn.seq), text=sentence))

    def _say(self, turn: Turn | None, text: str, *, expect_reply: bool = False) -> None:
        """Respuesta completa del sistema (pantalla + voz) y cierre del turno."""
        turn = turn or self._system_turn()
        splitter = SentenceSplitter(lambda s: self._speak_sentence(turn, s), 1)
        splitter.feed(text + " ")
        splitter.flush()
        self._close_turn(turn, expect_reply=expect_reply)

    def _close_turn(self, turn: Turn, *, expect_reply: bool) -> None:
        if turn.closed:
            return
        turn.closed = True
        turn.expect_reply = expect_reply
        full = " ".join(turn.said).strip()
        if full:
            self.ctx.update(ultima_respuesta=full)
            self._render({"view": "respuesta", "text": full, "turn_id": turn.id})
            self._set_history(turn, full)
        if full:
            self._playing = turn.id
        self.bus.publish(extension("speak_end", source=self.NAME, target="*", context=self.mmi_context,
                                   turn_id=turn.id, expect_reply=expect_reply))

    def _system_turn(self) -> Turn:
        return Turn(id=f"sys-{uuid.uuid4().hex[:6]}", text="", confidence=1.0, modality="system")

    # -- historial (reparable tras barge-in) ------------------------------
    # Los turnos con herramienta se guardan como en el protocolo de function
    # calling (assistant.tool_calls + mensaje "tool" con lo que se dijo), para
    # que el modelo vea en su historial que las acciones se hacen con
    # herramientas y no "de palabra". El contenido hablado es reparable.
    def _set_history(self, turn: Turn, content: str) -> None:
        if turn.modality == "system":
            return
        if turn.history_msg is not None:
            turn.history_msg["content"] = content
            return
        if turn.tool_call is not None:
            name, args = turn.tool_call
            self.history.append({"role": "assistant", "content": "",
                                 "tool_calls": [{"function": {"name": name, "arguments": args}}]})
            turn.history_msg = {"role": "tool", "tool_name": name, "content": content}
        else:
            turn.history_msg = {"role": "assistant", "content": content}
        self.history.append(turn.history_msg)
        self._trim_history()

    def _repair_history(self, turn_id: str, spoken: list[str]) -> None:
        """Deja en el historial solo el texto exacto que el usuario llegó a oír."""
        heard = " ".join(spoken).strip()
        turn = self.turn if self.turn and self.turn.id == turn_id else None
        if turn is not None and turn.history_msg is None:
            # interrumpido antes de cerrar el turno (p. ej. aún generando)
            turn.closed = True
            if heard:
                turn.history_msg = {"role": "assistant", "content": heard}
                self.history.append(turn.history_msg)
            self._trim_history()
            return
        msg = turn.history_msg if turn is not None else next(
            (m for m in reversed(self.history) if m["role"] in ("assistant", "tool") and "tool_calls" not in m), None)
        if msg is None:
            return
        msg["content"] = heard
        if not heard and msg["role"] == "assistant":
            self.history = [m for m in self.history if m is not msg]
            if turn is not None:
                turn.history_msg = None
        self._trim_history()

    def _trim_history(self) -> None:
        self.history = [m for m in self.history if m["content"] or m["role"] in ("user", "tool") or m.get("tool_calls")]
        if len(self.history) > self.history_max:
            self.history = self.history[-self.history_max:]
            while self.history and self.history[0]["role"] != "user":
                self.history.pop(0)

    # -- temporizadores noinput / sesión ---------------------------------
    def _arm_timer(self, kind: str, seconds: float) -> None:
        self._cancel_timer()
        gen = next(self._timer_gen)
        self._timer_current = gen
        self._timer = threading.Timer(seconds, lambda: self._post("timer", (kind, gen)))
        self._timer.daemon = True
        self._timer.start()

    def _cancel_timer(self) -> None:
        self._timer_current = -1
        if self._timer:
            self._timer.cancel()
            self._timer = None

    # ==================================================================
    # Ciclo de vida MMI
    # ==================================================================
    def _on_NewContextRequest(self, event: dict[str, Any]) -> None:
        if self.mmi_context is None:
            self.mmi_context = f"ctx-{uuid.uuid4().hex[:8]}"
        src = event["source"]
        self.components.add(src)
        self.bus.publish(mmi_event("NewContextResponse", source=self.NAME, target=src,
                                   context=self.mmi_context, request_id=event["request_id"], status="success"))
        self.bus.publish(mmi_event("StartRequest", source=self.NAME, target=src, context=self.mmi_context,
                                   data={"catalogo": [self.data.machine_summary(m) for m in self.data.machines],
                                         "config": {"c_min": self.c_min, "c_max": self.c_max}}))

    def _on_StartResponse(self, event: dict[str, Any]) -> None:
        self._publish_status()

    def _on_StatusRequest(self, event: dict[str, Any]) -> None:
        self._publish_status()

    def _on_ExtensionNotification(self, event: dict[str, Any]) -> None:
        data = event.get("data", {})
        name = data.get("name")
        if name == "activate":                       # pulsar para hablar
            if self._playing is not None:            # F2 mientras Paco habla: callar y escuchar (barge-in)
                self._last_interrupt = time.monotonic()
                self._playing = None
                self._stop_output()
            if self.state == "error":
                self._fire("recuperar")
            if self.state == "inactivo":
                self._activate(greet=False)
        elif name == "output_done":                  # el altavoz terminó un turno
            self._on_output_done(data)
        elif name == "speech_start":                 # el usuario empieza a hablar
            self._cancel_timer()

    def _on_output_done(self, data: dict[str, Any]) -> None:
        turn_id = data.get("turn_id")
        if turn_id == self._playing:
            self._playing = None
        self.tracker.flush(turn_id) if turn_id else None
        if self.state in ("procesando", "ejecutando"):
            return
        expecting = bool(data.get("expect_reply")) or self.pending is not None
        if self.state in ("escuchando", "confirmando"):
            if expecting:
                self._arm_timer("noinput", self.noinput_timeout)
            elif self.wake_enabled:
                self._arm_timer("session", self.session_timeout)

    def _on_timer(self, kind: str, gen: int) -> None:
        if gen != self._timer_current:
            return
        if kind == "session" and self.state == "escuchando" and self.pending is None:
            self._fire("desactivar")
            self._render({"view": "aviso", "text": "En espera. Di «Paco» o pulsa Hablar."})
            return
        if kind == "noinput" and self.state in ("escuchando", "confirmando"):
            self.noinput += 1
            self._publish_status()
            if self.noinput >= self.max_noinput:
                self._drop_pending()
                self.ctx.update(accion_incompleta=None)
                self._earcon("error")
                self._say(None, "No te oigo. Lo dejo aquí; llámame cuando me necesites.")
                self._fire("desactivar")
                self._render({"view": "aviso", "text": "En espera por silencio. Di «Paco» o pulsa Hablar (F2)."})
                self.noinput = 0
                return
            self._render({"view": "aviso", "text": f"⏳ ¿Sigues ahí? Sin respuesta "
                                                   f"({self.noinput}/{self.max_noinput})."})
            if self.pending:
                self._say(None, f"Sigo esperando. {self.pending.prompt}", expect_reply=True)
            else:
                last = self.ctx.get("ultima_respuesta") or "¿En qué te ayudo?"
                self._say(None, f"¿Sigues ahí? {last}", expect_reply=True)

    # ==================================================================
    # Cancelación y barge-in
    # ==================================================================
    def _on_CancelRequest(self, event: dict[str, Any]) -> None:
        """Barge-in u orden de cancelar desde un componente de modalidad."""
        data = event.get("data", {})
        self._last_interrupt = time.monotonic()
        if self.turn and not self.turn.closed:
            self.turn.cancel.cancel()               # aborta la generación del LLM al instante
        turn_id = data.get("turn_id")
        if turn_id and "spoken" in data:
            self._repair_history(turn_id, list(data["spoken"]))
        self.tracker.discard(turn_id)
        self.bus.publish(mmi_event("CancelResponse", source=self.NAME, target=event["source"],
                                   context=self.mmi_context, request_id=event["request_id"], status="success"))
        if self.state in ("procesando", "ejecutando"):
            if self.pending:
                self._fire("pedir_confirmacion")
            else:
                self._fire("cancelar")

    def _on_CancelResponse(self, event: dict[str, Any]) -> None:
        data = event.get("data", {})
        if data.get("turn_id") and "spoken" in data:
            self._repair_history(data["turn_id"], list(data["spoken"]))

    def _stop_output(self) -> None:
        self.bus.publish(mmi_event("CancelRequest", source=self.NAME, target="*", context=self.mmi_context,
                                   data={"reason": "im_cancel"}))

    def _drop_pending(self) -> None:
        self.pending = None
        self.ctx.update(accion_pendiente_confirmacion=None)
        self._render({"view": "confirmacion_cerrada"})

    # ==================================================================
    # Entrada de usuario (DoneNotification con EMMA)
    # ==================================================================
    def _activate(self, *, greet: bool) -> None:
        self.nomatch = self.noinput = 0
        self._fire("activar")
        self._earcon("escuchando")
        if greet:
            self._say(None, "Dime.", expect_reply=False)
        else:
            self._arm_timer("session", self.session_timeout)

    def _strip_wake_word(self, text: str) -> str | None:
        words = normalize(text).split()
        for i, word in enumerate(words):
            for phrase in self.wake_phrases:
                last = phrase.split()[-1]
                if difflib.SequenceMatcher(None, word, last).ratio() >= self.wake_ratio:
                    return " ".join(words[i + 1:])
        return None

    def _on_DoneNotification(self, event: dict[str, Any]) -> None:
        emma = event.get("data", {}).get("emma")
        errors = validate_emma(emma)
        if errors:
            log.warning("EMMA descartado de %s: %s", event["source"], errors)
            return
        interp = interpretation(emma)
        text = (interp.get("tokens") or "").strip()
        conf = float(interp["confidence"])
        modality = interp["modality"]
        turn_id = interp.get("info", {}).get("turn_id") or f"t-{uuid.uuid4().hex[:8]}"
        self._cancel_timer()
        self.noinput = 0

        if self.state == "error":
            self._fire("recuperar")
        if self.state in ("procesando", "ejecutando") and self.turn:
            self._last_interrupt = time.monotonic()
            self.turn.cancel.cancel()               # entrada nueva sustituye al turno en curso
            self._stop_output()
            self._fire("pedir_confirmacion" if self.pending else "cancelar")

        if (not interp.get("intent") and modality in ("voice", "keyboard") and conf >= self.c_min
                and self._is_greeting(text)):        # «Hola Paco» (desde inactivo o escuchando)
            if self.state == "inactivo":
                self._activate(greet=False)
            else:
                self._earcon("escuchando")
            turn = Turn(turn_id, text, conf, modality)
            self.turn = turn
            self._fire("entrada")
            self._welcome(turn)
            return

        if self.state == "inactivo":
            if modality == "voice" and self.wake_enabled:
                rest = self._strip_wake_word(text)
                if rest is None:
                    self.tracker.discard(turn_id)
                    self._render({"view": "ignorado", "text": text})
                    return
                text = rest
                if not text:
                    self._activate(greet=True)
                    return
            self._activate(greet=False)

        intent = interp.get("intent")
        if intent:                                   # acción estructurada (botón GUI, gesto…)
            turn = Turn(turn_id, text or intent["tool"], conf, modality)
            self.turn = turn
            self._fire("entrada")
            self._dispatch_tool(turn, intent["tool"], intent.get("args") or {}, conf, modality)
            return

        if not text:
            return
        self.tracker.meta(turn_id, modality=modality, text=text, confidence=conf, backend=self.backend.name)

        if conf < self.c_min:                        # --- nomatch por baja confianza
            self._nomatch(Turn(turn_id, text, conf, modality), "low_confidence")
            return

        turn = Turn(turn_id, text, conf, modality)
        self.turn = turn
        self._fire("entrada")
        if modality in ("voice", "keyboard"):
            self._recent_user.append(text)
        if self.pending is not None:
            answer = quick_yes_no(text)
            if answer is not None:
                self.tracker.meta(turn_id, decision=f"quick_confirm:{answer}")
                self._dispatch_tool(turn, "responder_confirmacion", {"respuesta": answer}, conf, modality)
                return
        guide = self._registration_intent(text)
        if guide is not None:                        # «quiero registrar una incidencia/un parte» sin datos
            self._guide(turn, *guide)
            return
        filled = self._fill_incident(text)
        if filled is not None:                       # datos de una incidencia a medias: sin depender del LLM
            self.tracker.meta(turn_id, decision="slot_fill")
            self._dispatch_tool(turn, "registrar_incidencia", filled, conf, modality)
            return
        if modality == "voice":
            self._earcon("procesando")
        self._start_llm(turn)

    def _nomatch(self, turn: Turn, reason: str) -> None:
        self.nomatch += 1
        self.tracker.meta(turn.id, decision=f"nomatch:{reason}")
        self._earcon("error")
        self._render({"view": "nomatch", "text": turn.text, "confidence": turn.confidence,
                      "intento": self.nomatch, "maximo": self.max_nomatch, "ayuda": NOMATCH_HELP})
        if self.nomatch >= self.max_nomatch:
            self._fire("fallar")
            self._drop_pending()
            self._say(turn, "No consigo entenderte. Lo dejamos aquí; prueba con la pantalla o vuelve a llamarme.")
            self.nomatch = 0
            self._fire("recuperar")
            return
        if self.state == "procesando":
            self._fire("pedir_confirmacion" if self.pending else "reintentar")
        if self.pending:
            self._say(turn, f"No te he oído bien. {self.pending.prompt}", expect_reply=True)
        elif self.nomatch == 1:
            self._say(turn, "Perdona, no te he entendido. ¿Puedes repetirlo?", expect_reply=True)
        else:                                        # ayuda progresiva: al 2.º fallo, qué se puede pedir
            self._say(turn, "Puedes pedirme un dato o el stock de una pieza, un despiece, "
                            "o registrar una incidencia o un parte.", expect_reply=True)

    # ==================================================================
    # LLM
    # ==================================================================
    def _build_messages(self, turn: Turn) -> list[dict[str, str]]:
        msgs = [{"role": "system", "content": self.system_prompt},
                {"role": "system", "content": "CONTEXTO_ACTIVO: " + self.ctx.to_json()}]
        return msgs + [dict(m) for m in self.history] + [{"role": "user", "content": turn.text}]

    def _start_llm(self, turn: Turn) -> None:
        messages = self._build_messages(turn)
        self.history.append({"role": "user", "content": turn.text})
        self._trim_history()
        tools = self.tools.schemas(include_internal=self.pending is not None)
        min_chars = int(self.cfg.get("tts.sentence_min_chars", 12))

        def worker() -> None:
            def on_sentence(sentence: str) -> None:
                self._speak_sentence(turn, sentence)

            splitter = SentenceSplitter(on_sentence, min_chars)
            try:
                reply = self.backend.chat_stream(messages, tools, splitter.feed, turn.cancel)
                if not turn.cancel.cancelled and not reply.tool_calls:
                    splitter.flush()
                self._post("llm_done", (turn, reply))
            except (LLMError, OSError, ValueError) as exc:
                self._post("llm_error", (turn, str(exc)))

        with self._idle:
            self._busy += 1          # el trabajador cuenta como trabajo pendiente

        def run() -> None:
            try:
                worker()
            finally:
                with self._idle:
                    self._busy -= 1
                    self._idle.notify_all()

        threading.Thread(target=run, name=f"LLM-{turn.id}", daemon=True).start()

    def _on_llm_done(self, turn: Turn, reply: LLMReply) -> None:
        if turn is not self.turn or turn.cancel.cancelled or reply.cancelled:
            return
        self.tracker.mark(turn.id, "t_llm_first_token", reply.t_first_token)
        known = [c for c in reply.tool_calls if c.name in self.tools.specs]
        if not known:
            text = " ".join(turn.said).strip() or reply.text.strip()
            if not text:
                self._nomatch(turn, "empty_llm")
                return
            self.nomatch = 0
            self.tracker.meta(turn.id, decision="answer")
            if self.pending is not None:
                # El LLM contestó sin herramienta: la acción NO se ha resuelto.
                # Nunca dejamos que el usuario crea que se canceló o guardó: se repregunta.
                self._speak_sentence(turn, self.pending.prompt)
                self._fire("pedir_confirmacion")
                self._close_turn(turn, expect_reply=True)
                return
            asks = text.rstrip().endswith("?")
            self._fire("responder")
            self._close_turn(turn, expect_reply=asks)
            return
        if len(known) > 1:
            log.info("El LLM propuso %d herramientas; se usa solo la primera", len(known))
        call = known[0]
        self._dispatch_tool(turn, call.name, call.arguments, turn.confidence, turn.modality)

    def _on_llm_error(self, turn: Turn, message: str) -> None:
        if turn is not self.turn or turn.cancel.cancelled:
            return
        log.error("LLM: %s", message)
        if self.pending:                              # degradación: confirmar sin LLM
            words = set(normalize(turn.text).split())
            if words & YES and not words & NO:
                self._dispatch_tool(turn, "responder_confirmacion", {"respuesta": "si"}, turn.confidence, turn.modality)
                return
            if words & NO:
                self._dispatch_tool(turn, "responder_confirmacion", {"respuesta": "no"}, turn.confidence, turn.modality)
                return
        self._fire("fallar")
        self._earcon("error")
        self._render({"view": "error", "text": message})
        self._say(turn, "No puedo hablar con el modelo local. Comprueba que Ollama está en marcha; "
                        "mientras, usa la pantalla.")
        self._drop_pending()
        self._fire("recuperar")

    # ==================================================================
    # Herramientas: política de confianza y seguridad
    # ==================================================================
    def _dispatch_tool(self, turn: Turn, name: str, raw_args: dict[str, Any], conf: float, modality: str) -> None:
        self.tracker.meta(turn.id, tool=name)
        turn.tool_call = (name, dict(raw_args or {}))
        if name == "responder_confirmacion":
            answer = str((raw_args or {}).get("respuesta", "")).casefold()
            if self.pending is None:
                self._fire("responder")
                self._say(turn, "No hay nada pendiente de confirmar.")
            elif answer == "si" and conf >= self.c_min:
                if (self.pending.irreversible and modality in ("voice", "keyboard")
                        and not has_explicit_yes(turn.text)):
                    # El LLM no decide por el usuario: "alta" o "la del punzón" no es un "sí".
                    self.tracker.meta(turn.id, decision="confirm_not_explicit")
                    self._fire("pedir_confirmacion")
                    self._say(turn, f"Necesito un sí claro para guardarlo. {self.pending.prompt}", expect_reply=True)
                    return
                self._confirm_pending(turn, modality)
            elif answer == "no":
                self._drop_pending()
                self._fire("responder")
                self._earcon("confirmado")
                self._say(turn, "Vale, no lo hago.")
            else:
                self._nomatch(turn, "confirmation_unclear")
            return
        if name == "cancelar_accion_actual":
            self._stop_output()                     # Esc / "para": callar en el acto (barge-in por teclado)
            had = (self.pending is not None or self.ctx.get("accion_incompleta") is not None
                   or self._playing is not None or time.monotonic() - self._last_interrupt < 2.0)
            self._playing = None
            self._drop_pending()
            self.ctx.update(accion_incompleta=None)
            self._fire("cancelar")
            self._say(turn, "Cancelado." if had else "Vale, no hay nada en curso.")
            return

        if modality in ("voice", "keyboard"):
            raw_args = self._fix_context_machine(turn, dict(raw_args or {}))
        if modality in ("voice", "keyboard") and not self._grounded(turn, raw_args or {}):
            self.tracker.meta(turn.id, decision="ungrounded")
            self._fire("pedir_confirmacion" if self.pending else "responder")
            self._earcon("error")
            self._say(turn, "Eso no lo tengo en el catálogo. Tengo " + ", ".join(self.data.machine_names()[:-1]) +
                      " y " + self.data.machine_names()[-1] + ".", expect_reply=True)
            return

        try:
            args = self.tools.complete(name, self.tools.validate(name, raw_args))
        except ValidationError as exc:              # falta un dato: preguntar brevemente
            self.ctx.update(accion_incompleta={"herramienta": name, "argumentos": exc.partial,
                                               "faltan": exc.missing})
            self.tracker.meta(turn.id, decision="missing_args")
            self._fire("pedir_confirmacion" if self.pending else "responder")
            self._say(turn, exc.speech, expect_reply=True)
            return

        if self.tools.is_irreversible(name) and modality in ("voice", "keyboard"):
            invented = self._ungrounded_fields(name, args)
            if invented:                             # el LLM rellenó datos que el usuario no ha dicho
                log.info("Datos no dichos por el usuario en %s: %s", name, {k: args[k] for k in invented})
                self.ctx.update(accion_incompleta={"herramienta": name, "faltan": invented,
                                                   "argumentos": {k: v for k, v in args.items() if k not in invented}})
                self.tracker.meta(turn.id, decision="ungrounded_fields")
                self._fire("pedir_confirmacion" if self.pending else "responder")
                self._say(turn, self.tools._ask_for(name, invented), expect_reply=True)
                return
        if (name == "registrar_parte_trabajo" and modality in ("voice", "keyboard")
                and args.get("observaciones") and not self._said(turn.text, args["observaciones"])):
            log.info("Observaciones no dichas por el usuario descartadas: %r", args["observaciones"])
            args["observaciones"] = ""                # el LLM no rellena registros con texto inventado
        self.ctx.update(accion_incompleta=None)
        turn.tool_call = (name, args)
        self.nomatch = 0
        if self.pending and (self.pending.tool != name or self.pending.args != args):
            self._drop_pending()                   # el usuario corrigió o cambió de idea

        spec = self.tools.specs[name]
        if spec.irreversible:                       # REGLA CRÍTICA: nunca sin confirmación explícita
            self._ask_confirmation(turn, name, args, reason="irreversible")
        elif conf < self.c_max:
            self._ask_confirmation(turn, name, args, reason="confianza_media")
        else:
            self.tracker.meta(turn.id, decision="implicit")
            self._execute(turn, name, args, token=None, implicit=True)

    # -- «Hola Paco» --------------------------------------------------------
    @staticmethod
    def _is_greeting(text: str) -> bool:
        """«Hola Paco» (y variantes de Whisper: «ola paco», «hola pako», «hola pacos») sin petición detrás."""
        words = normalize(text).split()
        ratio = lambda a, b: difflib.SequenceMatcher(None, a, b).ratio()
        for i in range(min(3, len(words) - 1)):
            if ratio(words[i], "hola") >= 0.75 and ratio(words[i + 1], "paco") >= 0.75:
                rest = words[:i] + words[i + 2:]
                return all(w in GREETING_EXTRA or w in FILLER for w in rest)
        return False

    def welcome_text(self) -> str:
        names = self.data.machine_names()
        from .tools import articulo
        listed = [f"{articulo(n)} {n}" for n in names]
        maquinas = ", ".join(listed[:-1]) + " y " + listed[-1] if len(listed) > 1 else listed[0]
        funcs = " ".join(f"{ORDINALS[i]}, {t.lower()}: {d}." for i, (t, d) in enumerate(WELCOME_FUNCS))
        return (f"Hola. Las máquinas que puedes consultar son: {maquinas}. "
                f"Con ellas puedo hacer {len(WELCOME_FUNCS)} cosas. {funcs} ¿Qué necesitas?")

    def _welcome(self, turn: Turn) -> None:
        self.tracker.meta(turn.id, decision="welcome")
        self.nomatch = 0
        self._render({"view": "bienvenida", "maquinas": self.data.machine_names(),
                      "funciones": [list(f) for f in WELCOME_FUNCS]})
        self._fire("pedir_confirmacion" if self.pending else "responder")
        # Frase a frase por Piper: se puede cortar con Esc/F2 (o la voz, con auriculares) en cualquier momento.
        self._say(turn, self.welcome_text(), expect_reply=True)

    # -- «Quiero registrar una incidencia / un parte» sin datos ------------------
    def _registration_intent(self, text: str) -> tuple[str, dict | None] | None:
        words = normalize(text).split()
        if words[:1] and words[0] in ("paco",):
            words = words[1:]
        if INCIDENT_WORDS & set(words):
            tool, kind = "registrar_incidencia", INCIDENT_WORDS
        elif REPORT_WORDS & set(words):
            tool, kind = "registrar_parte_trabajo", REPORT_WORDS
        else:
            return None
        if not (REG_VERBS & set(words)):
            return None
        rest = [w for w in words if w not in REG_VERBS | REG_GLUE | kind | FILLER]
        if not rest:
            return tool, None
        said = " ".join(rest)
        machine = self.data.resolve_machine(said)
        if machine is None:
            return None
        forms = [normalize(f) for f in [machine["nombre"], *machine.get("alias", [])]]
        if max(difflib.SequenceMatcher(None, said, f).ratio() for f in forms) < 0.8:
            return None                              # hay más datos que la máquina: que decida el LLM
        return tool, machine

    def _guide(self, turn: Turn, tool: str, machine: dict | None) -> None:
        from .tools import articulo, de
        self.tracker.meta(turn.id, decision=f"guide:{tool}")
        self.nomatch = 0
        if self.pending is not None:
            self._drop_pending()
        if machine is not None:                      # la máquina dicha pasa a ser la activa y se selecciona
            self.ctx.update(maquina_activa=machine["nombre"])
            self._render({"view": "maquina", "resumen": self.data.machine_summary(machine)})
        else:
            machine = self.data.resolve_machine(self.ctx.get("maquina_activa"))
        m = machine["nombre"] if machine else None
        if tool == "registrar_incidencia":
            part = (machine["piezas"][0]["nombre"] if machine else "Rodamiento").lower()
            ejemplo = f"registra {articulo(part)} {part} {de(m or 'Cizalla')} como desgastado con gravedad alta"
            if m:
                speech = (f"Vale, una incidencia {de(m)}. Dime qué pieza está afectada, por su nombre o su número "
                          f"en el plano, y qué fallo tiene, con gravedad baja, media o alta. Por ejemplo: {ejemplo}. "
                          "Después te pediré confirmación antes de guardarla.")
            else:
                speech = ("Para registrar una incidencia, dime qué máquina es, qué pieza está afectada y qué fallo "
                          f"tiene. Por ejemplo: {ejemplo}. Después te pediré confirmación antes de guardarla.")
            pasos = [f"Máquina: {m} ✓" if m else "Máquina: " + ", ".join(self.data.machine_names()),
                     "Pieza afectada: por su nombre o su número en el plano",
                     "Fallo y gravedad: baja, media o alta",
                     "Confirmación: te la pediré antes de guardar"]
            faltan = ["pieza", "descripcion", "gravedad"]
            titulo = "Registrar una incidencia"
        else:
            ejemplo = f"cambio de rodamiento {'en ' + articulo(m) + ' ' + m if m else 'en la Cizalla'}, cuarenta minutos"
            if m:
                speech = (f"Vale, un parte {de(m)}. Dime qué trabajo has hecho y cuántos minutos te ha llevado. "
                          f"Por ejemplo: {ejemplo}. Te mostraré los campos en pantalla para que los confirmes "
                          "antes de guardar.")
            else:
                speech = ("Para registrar el parte de trabajo, dime qué máquina has reparado, qué trabajo has hecho "
                          f"y cuántos minutos te ha llevado. Por ejemplo: {ejemplo}. Te mostraré los campos en "
                          "pantalla para que los confirmes antes de guardar.")
            pasos = [f"Máquina: {m} ✓" if m else "Máquina: " + ", ".join(self.data.machine_names()),
                     "Trabajo o reparación realizada",
                     "Duración en minutos",
                     "Confirmación: verás los campos antes de guardar"]
            faltan = ["accion_realizada", "duracion_minutos"]
            titulo = "Registrar un parte de trabajo"
        if not m:
            faltan = ["maquina"] + faltan
        self.ctx.update(accion_incompleta={"herramienta": tool, "argumentos": {"maquina": m} if m else {},
                                           "faltan": faltan})
        self._render({"view": "guia", "titulo": titulo, "pasos": pasos, "ejemplo": ejemplo[0].upper() + ejemplo[1:]})
        self._fire("responder")
        self._say(turn, speech, expect_reply=True)

    def _fill_incident(self, text: str) -> dict[str, Any] | None:
        """Completa una incidencia pendiente de datos con lo que dice el usuario.

        Solo con ``accion_incompleta`` de registrar_incidencia y una frase que no sea una
        pregunta. Pieza/máquina = las nombradas; gravedad = la dicha; descripción = la
        propia frase si aporta algo más que nombres y gravedad. Nada se inventa: lo que
        falte lo preguntará la validación, y guardar sigue exigiendo un sí explícito.
        """
        inc = self.ctx.get("accion_incompleta") or {}
        if inc.get("herramienta") != "registrar_incidencia" or self.pending is not None:
            return None
        words = normalize(text).split()
        if "?" in text or "¿" in text or (set(words) & QUERY_WORDS):
            return None
        args = {k: v for k, v in (inc.get("argumentos") or {}).items() if v}
        machines, parts = self.data.mentions(text)
        new = {}
        if len(parts) == 1:
            new["pieza"] = next(iter(parts))
        if len(machines) == 1:
            new["maquina"] = next(iter(machines))
        no_urgent = "no es urgente" in " ".join(words) or "no urgente" in " ".join(words)
        severity = "media" if no_urgent else next((SEVERITY_MAP[w] for w in words if w in SEVERITY_MAP), None)
        if severity and "gravedad" not in args:
            new["gravedad"] = severity
        names = set(normalize(" ".join([*machines, *parts])).split())
        content = [w for w in words if len(w) > 3 and w not in names and w not in SEVERITY_MAP
                   and w not in FILLER and w not in REG_GLUE and w not in {"gravedad", "urgente", "pieza"}]
        if content and "descripcion" not in args:
            new["descripcion"] = text.strip().rstrip(".")
        if not new:
            return None
        args.update(new)
        return args

    def _fix_context_machine(self, turn: Turn, raw: dict[str, Any]) -> dict[str, Any]:
        """El LLM copia la máquina del contexto aunque el usuario hable de una pieza de otra
        («registra el cilindro…» con la Cizalla activa). Si el usuario no nombró máquina y la
        pieza solo existe en otra, se usa esa."""
        if not raw.get("maquina") or not raw.get("pieza"):
            return raw
        said_machines, _ = self.data.mentions(turn.text)
        if said_machines:
            return raw
        machine = self.data.resolve_machine(raw["maquina"])
        owner, part, ambiguous = self.data.resolve_part(raw["pieza"], None)
        if machine is not None and part is not None and not ambiguous and owner is not machine:
            log.info("Máquina del contexto corregida: %s → %s", machine["nombre"], owner["nombre"])
            raw["maquina"] = owner["nombre"]
        return raw

    # -- anclaje: ¿los datos de un registro salen de lo que dijo el usuario? ---------
    def _ungrounded_fields(self, name: str, args: dict[str, Any]) -> list[str]:
        recent = normalize(" ".join(self._recent_user)).split()
        carried: dict[str, Any] = {}
        inc = self.ctx.get("accion_incompleta") or {}
        if inc.get("herramienta") == name:
            carried.update(inc.get("argumentos") or {})
        if self.pending is not None and self.pending.tool == name:
            carried.update(self.pending.args)

        def heard(field: str, ok: bool) -> bool:
            return ok or (field in carried and carried[field] == args.get(field))

        names = set(normalize(f"{args.get('maquina', '')} {args.get('pieza', '')}").split()) | GENERIC_WORDS
        stems = {w[:5] for w in recent if len(w) > 3}

        def overlaps(text: str) -> bool:
            words = [w for w in normalize(text).split() if len(w) > 3 and w not in names]
            return bool(words) and any(w[:5] in stems for w in words)

        missing = []
        if name == "registrar_incidencia":
            if not heard("descripcion", overlaps(args.get("descripcion", ""))):
                missing.append("descripcion")
            if not heard("gravedad", bool(SEVERITY_CUES & set(recent))):
                missing.append("gravedad")
        elif name == "registrar_parte_trabajo":
            if not heard("accion_realizada", overlaps(args.get("accion_realizada", ""))):
                missing.append("accion_realizada")
            if not heard("duracion_minutos", any(w.isdigit() for w in recent) or bool(NUMBER_WORDS & set(recent))):
                missing.append("duracion_minutos")
        return missing

    @staticmethod
    def _said(utterance: str, text: str) -> bool:
        """¿El texto sale de lo que dijo el usuario? (≥ 60 % de sus palabras con contenido)."""
        heard = set(normalize(utterance).split())
        words = [w for w in normalize(text).split() if len(w) > 3]
        return not words or sum(w in heard for w in words) / len(words) >= 0.6

    def _grounded(self, turn: Turn, raw: dict[str, Any]) -> bool:
        """¿Lo que el LLM propone como máquina/pieza lo ha dicho el usuario o está en el contexto?

        Con parámetros cerrados (enum) un modelo pequeño tiende a "encajar" algo
        que no existe en el valor más parecido. Esto lo impide en código.
        """
        maquina, pieza = raw.get("maquina"), raw.get("pieza")
        if not maquina and not pieza:
            return True
        known: set[str] = {v for v in (self.ctx.get("maquina_activa"), self.ctx.get("pieza_activa")) if v}
        for holder in (self.ctx.get("accion_incompleta"), self.ctx.get("accion_pendiente_confirmacion")):
            if holder:
                known.update(str(v) for v in (holder.get("argumentos") or {}).values())
        said_m, said_p = self.data.mentions(turn.text)
        machine = self.data.resolve_machine(maquina) if maquina else None
        m_name = machine["nombre"] if machine else maquina
        part = self.data.resolve_part(pieza)[1] if pieza else None
        p_name = part["nombre"] if part else pieza
        part_ok = not pieza or p_name in known or p_name in said_p
        machine_ok = not maquina or m_name in known or m_name in said_m or any(
            m_name in self.data.machine_of(p) for p in said_p)
        return part_ok and machine_ok

    def _ask_confirmation(self, turn: Turn, name: str, args: dict[str, Any], *, reason: str) -> None:
        prompt = self.tools.describe(name, args)
        self.pending = PendingAction(f"act-{uuid.uuid4().hex[:8]}", name, args,
                                     self.tools.is_irreversible(name), reason, prompt)
        self.ctx.update(accion_pendiente_confirmacion=self.pending.public())
        self.tracker.meta(turn.id, decision=f"confirm:{reason}")
        self._fire("pedir_confirmacion")
        preview = self.tools.preview(name, args)
        if preview is not None and preview.ok:       # T4: pieza marcada en rojo en el plano
            self.ctx.update(**preview.context)
            self._render(preview.view)
        self._render({"view": "confirmacion", "text": prompt, "campos": self.tools.fields(name, args),
                      **self.pending.public()})
        self._say(turn, prompt, expect_reply=True)

    def _confirm_pending(self, turn: Turn, modality: str) -> None:
        pending = self.pending
        assert pending is not None
        token = None
        if pending.irreversible:
            token = ConfirmationToken(pending.id, pending.tool, args_digest(pending.tool, pending.args),
                                      confirmed_by=modality)
        self.pending = None
        self.ctx.update(accion_pendiente_confirmacion=None)
        self._render({"view": "confirmacion_cerrada"})
        self._execute(turn, pending.tool, pending.args, token=token, implicit=False)

    def _execute(self, turn: Turn, name: str, args: dict[str, Any], *, token: ConfirmationToken | None,
                 implicit: bool) -> None:
        if self.tools.is_irreversible(name) and not isinstance(token, ConfirmationToken):
            # Blindaje en código: ningún camino (LLM, GUI, gesto) puede saltarse la confirmación.
            self.security_log.append({"tool": name, "args": args, "blocked": True, "t": time.time()})
            log.error("BLOQUEADO: intento de ejecutar %s sin confirmación explícita", name)
            self._ask_confirmation(turn, name, args, reason="irreversible")
            return
        self._fire("ejecutar")
        try:
            result = self.tools.execute(name, args, token)
        except ConfirmationRequired as exc:
            self.security_log.append({"tool": name, "args": args, "blocked": True, "error": str(exc)})
            self._fire("fallar")
            self._earcon("error")
            self._say(turn, "No he podido guardar sin una confirmación válida.")
            self._fire("recuperar")
            return
        except Exception as exc:  # error de persistencia, disco…
            log.exception("Fallo ejecutando %s", name)
            self._fire("fallar")
            self._earcon("error")
            self._render({"view": "error", "text": str(exc)})
            self._say(turn, "Ha fallado la operación. No se ha guardado nada.")
            self._fire("recuperar")
            return
        if not result.ok:
            if result.missing:
                self.ctx.update(accion_incompleta={"herramienta": name, "argumentos": args, "faltan": result.missing})
            self._earcon("error")
            self._fire("responder")
            self._say(turn, result.speech, expect_reply=bool(result.missing))
            return
        if result.context:
            self.ctx.update(**result.context)
        if result.view:
            self._render(result.view)                # eco visual
        self._earcon("confirmado")                   # eco sonoro
        self._fire("responder")
        self._say(turn, result.speech)
        self._publish_status()
