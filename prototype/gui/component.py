"""GUIModalityComponent: puente entre el bus MMI y Qt.

Los eventos llegan desde cualquier hilo; se reenvían al hilo de Qt mediante
una señal (conexión en cola). En sentido contrario, la ventana solo puede
pedir cosas al IM emitiendo EMMA (texto tecleado o ``intent`` de un botón):
no contiene lógica de negocio.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..mmi.bus import EventBus, extension
from ..mmi.emma import make_emma
from ..mmi.modality import ModalityComponent


class _Bridge(QObject):
    event = Signal(dict)


class GUIModalityComponent(ModalityComponent):
    def __init__(self, bus: EventBus):
        super().__init__("gui", bus)
        self.bridge = _Bridge()
        self.catalog: list[dict] = []
        bus.subscribe("StartRequest", self._forward)
        bus.subscribe("CancelRequest", self._forward)

    def start(self) -> None:
        self.request_context()

    # eventos del IM y de la voz dirigidos a la GUI o a todos
    def on_extension(self, event) -> None:
        self.bridge.event.emit(event)

    def _forward(self, event) -> None:
        if event.get("target") in (self.name, "*"):
            if event["mmi"] == "StartRequest":
                self.catalog = event.get("data", {}).get("catalogo", [])
            self.bridge.event.emit(event)

    # ---- acciones del usuario → EMMA ---------------------------------------
    def send_text(self, text: str) -> None:
        text = text.strip()
        if text:
            self.send_done(make_emma(modality="keyboard", confidence=1.0, tokens=text, process="qt-lineedit"))

    def send_intent(self, tool: str, args: dict | None = None, label: str = "") -> None:
        self.send_done(make_emma(modality="gui", confidence=1.0, tokens=label or tool,
                                 intent={"tool": tool, "args": args or {}}, process="qt-widget"))

    def push_to_talk(self) -> None:
        self.send_extension("activate")

    def set_vad(self, backend: str) -> None:
        """Preferencia de interfaz → componente de voz (no es una petición de diálogo)."""
        self.bus.publish(extension("set_vad", source=self.name, target="speech", context=self.context,
                                   backend=backend))

    def cancel(self) -> None:
        self.send_intent("cancelar_accion_actual", label="Cancelar")
