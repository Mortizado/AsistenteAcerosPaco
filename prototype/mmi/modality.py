"""Clase base de los componentes de modalidad (W3C MMI *Modality Component*).

Un componente solo habla con el InteractionManager a través del bus,
enviando/recibiendo eventos MMI cuyo contenido semántico va en EMMA.
"""

from __future__ import annotations

import logging
from typing import Any

from .bus import EventBus, extension, mmi_event
from .emma import validate_emma

IM_NAME = "IM"


class ModalityComponent:
    def __init__(self, name: str, bus: EventBus):
        self.name = name
        self.bus = bus
        self.context: str | None = None
        self.active = False
        self.log = logging.getLogger(f"paco.{name}")
        bus.subscribe("NewContextResponse", self._filter(self._on_new_context_response))
        bus.subscribe("StartRequest", self._filter(self._on_start_request))
        bus.subscribe("CancelRequest", self._filter(self._on_cancel_request))
        bus.subscribe("PauseRequest", self._filter(self.on_pause))
        bus.subscribe("ResumeRequest", self._filter(self.on_resume))
        bus.subscribe("ClearContextRequest", self._filter(self._on_clear_context))
        bus.subscribe("ExtensionNotification", self._filter(self.on_extension))

    # -- filtrado por destinatario ---------------------------------------
    def _filter(self, handler):
        def wrapped(event: dict[str, Any]) -> None:
            if event.get("target") in (self.name, "*"):
                handler(event)
        return wrapped

    # -- salida hacia el IM --------------------------------------------------
    def request_context(self) -> None:
        self.bus.publish(mmi_event("NewContextRequest", source=self.name, target=IM_NAME))

    def send_done(self, emma: dict[str, Any], **extra: Any) -> None:
        errors = validate_emma(emma)
        if errors:
            raise ValueError(f"EMMA inválido desde {self.name}: {errors}")
        self.bus.publish(mmi_event("DoneNotification", source=self.name, target=IM_NAME,
                                   context=self.context, status="success",
                                   data={"emma": emma, **extra}))

    def send_extension(self, name: str, **data: Any) -> None:
        self.bus.publish(extension(name, source=self.name, target=IM_NAME,
                                   context=self.context, **data))

    def send_cancel(self, **data: Any) -> None:
        self.bus.publish(mmi_event("CancelRequest", source=self.name, target=IM_NAME,
                                   context=self.context, data=data))

    # -- entrada desde el IM -----------------------------------------------
    def _on_new_context_response(self, event):
        self.context = event.get("context")

    def _on_start_request(self, event):
        self.context = event.get("context") or self.context
        self.active = True
        self.on_start(event)
        self.bus.publish(mmi_event("StartResponse", source=self.name, target=IM_NAME,
                                   context=self.context, request_id=event["request_id"],
                                   status="success"))

    def _on_cancel_request(self, event):
        info = self.on_cancel(event) or {}
        self.bus.publish(mmi_event("CancelResponse", source=self.name, target=IM_NAME,
                                   context=self.context, request_id=event["request_id"],
                                   status="success", data=info))

    def _on_clear_context(self, event):
        self.active = False
        self.context = None

    # -- ganchos para las subclases ---------------------------------------
    def on_start(self, event: dict[str, Any]) -> None: ...

    def on_cancel(self, event: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def on_pause(self, event: dict[str, Any]) -> None: ...

    def on_resume(self, event: dict[str, Any]) -> None: ...

    def on_extension(self, event: dict[str, Any]) -> None: ...
