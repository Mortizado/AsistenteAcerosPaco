"""Interfaz preparada para el Hito 3: GestureModalityComponent.

El componente de gestos solo tendrá que traducir lo que reconozca la cámara
(MediaPipe u otro) a EMMA con ``modality="gesture"`` y un ``intent`` cerrado
de las mismas herramientas del dominio, p. ej.::

    gesture.emit_gesture("swipe_left", confidence=0.91)
    # → intent {"tool": "navegar_vista", "args": {"accion": "siguiente_pagina"}}

El InteractionManager aplicará la misma política de confianza y la misma
protección de acciones irreversibles que con la voz.
"""

from __future__ import annotations

from .mmi.bus import EventBus
from .mmi.emma import make_emma
from .mmi.modality import ModalityComponent

# Vocabulario gestual → (herramienta, argumentos). Cerrado y revisable.
GESTURE_MAP: dict[str, tuple[str, dict]] = {
    "swipe_left": ("navegar_vista", {"accion": "siguiente_pagina"}),
    "swipe_right": ("navegar_vista", {"accion": "pagina_anterior"}),
    "pinch_out": ("navegar_vista", {"accion": "zoom_in"}),
    "pinch_in": ("navegar_vista", {"accion": "zoom_out"}),
    "open_palm": ("cancelar_accion_actual", {}),
    "thumbs_up": ("responder_confirmacion", {"respuesta": "si"}),
    "thumbs_down": ("responder_confirmacion", {"respuesta": "no"}),
}


class GestureModalityComponent(ModalityComponent):
    def __init__(self, bus: EventBus):
        super().__init__("gesture", bus)

    def start(self) -> None:
        self.request_context()

    def emit_gesture(self, gesture: str, confidence: float) -> None:
        if gesture not in GESTURE_MAP:
            raise ValueError(f"Gesto no soportado: {gesture}")
        tool, args = GESTURE_MAP[gesture]
        self.send_done(make_emma(modality="gesture", confidence=confidence, tokens=gesture,
                                 intent={"tool": tool, "args": args}, process="gesture-stub"))
