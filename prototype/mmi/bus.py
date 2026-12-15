"""Bus de eventos MMI seguro entre hilos.

Los eventos son diccionarios JSON-serializables con la forma de los eventos
del ciclo de vida W3C MMI::

    {"mmi": "DoneNotification", "context": "ctx-…", "source": "speech",
     "target": "IM", "request_id": "req-…", "status": "success", "data": {...}}

El despacho es síncrono en el hilo del publicador, por lo que los
suscriptores deben ser rápidos (encolar trabajo, emitir una señal Qt…).
El InteractionManager, por ejemplo, solo mete el evento en su buzón.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections import defaultdict
from typing import Any, Callable

log = logging.getLogger("paco.bus")

# Eventos del ciclo de vida W3C MMI que usamos.
LIFECYCLE = (
    "NewContextRequest", "NewContextResponse",
    "StartRequest", "StartResponse",
    "DoneNotification",
    "CancelRequest", "CancelResponse",
    "PauseRequest", "ResumeRequest",
    "StatusRequest", "StatusResponse",
    "ClearContextRequest",
    "ExtensionNotification",
)

Handler = Callable[[dict[str, Any]], None]


def mmi_event(kind: str, *, source: str, target: str, context: str | None = None,
              data: dict[str, Any] | None = None, request_id: str | None = None,
              status: str | None = None) -> dict[str, Any]:
    if kind not in LIFECYCLE:
        raise ValueError(f"Evento MMI desconocido: {kind}")
    event = {
        "mmi": kind,
        "source": source,
        "target": target,
        "context": context,
        "request_id": request_id or f"req-{uuid.uuid4().hex[:8]}",
        "data": data or {},
    }
    if status is not None:
        event["status"] = status
    return event


def extension(name: str, *, source: str, target: str, context: str | None = None,
              **data: Any) -> dict[str, Any]:
    """Atajo para ``ExtensionNotification`` con ``data.name``."""
    return mmi_event("ExtensionNotification", source=source, target=target,
                     context=context, data={"name": name, **data})


class EventBus:
    """Publicación/suscripción por tipo de evento MMI (``"*"`` recibe todos)."""

    def __init__(self, *, validate_json: bool = False):
        self._subs: dict[str, list[Handler]] = defaultdict(list)
        self._lock = threading.RLock()
        self.validate_json = validate_json
        self.trace: list[dict[str, Any]] | None = None  # activable en pruebas

    def subscribe(self, kind: str, handler: Handler) -> None:
        with self._lock:
            self._subs[kind].append(handler)

    def unsubscribe(self, kind: str, handler: Handler) -> None:
        with self._lock:
            if handler in self._subs.get(kind, []):
                self._subs[kind].remove(handler)

    def publish(self, event: dict[str, Any]) -> None:
        if self.validate_json:
            json.dumps(event)  # garantiza que solo viaja JSON por el bus
        if self.trace is not None:
            self.trace.append(event)
        with self._lock:
            handlers = list(self._subs.get(event["mmi"], ())) + list(self._subs.get("*", ()))
        for handler in handlers:
            try:
                handler(event)
            except Exception:  # un componente roto no debe tumbar al resto
                log.exception("Error en suscriptor de %s", event["mmi"])
