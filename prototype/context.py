"""Memoria de estado del diálogo, externa al LLM.

Se serializa como JSON y se inyecta en cada turno del modelo para resolver
referencias como "¿y hay repuesto?" o "regístrala como desgastada" sin que
el LLM tenga que recordar nada por sí mismo. Solo el InteractionManager la
modifica, y únicamente con valores ya validados contra el catálogo.
"""

from __future__ import annotations

import copy
import json
import threading
from typing import Any

DEFAULTS: dict[str, Any] = {
    "maquina_activa": None,
    "pieza_activa": None,
    "pagina_despiece": None,
    "nivel_zoom": 1.0,
    "desplazamiento": [0, 0],
    "vista_activa": "inicio",
    "accion_pendiente_confirmacion": None,
    "accion_incompleta": None,
    "ultima_respuesta": None,
}


class DialogContext:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state = copy.deepcopy(DEFAULTS)

    def get(self, key: str) -> Any:
        with self._lock:
            return copy.deepcopy(self._state[key])

    def update(self, **changes: Any) -> None:
        with self._lock:
            for key, value in changes.items():
                if key not in self._state:
                    raise KeyError(f"Campo de contexto desconocido: {key}")
                if key == "maquina_activa" and value != self._state["maquina_activa"]:
                    # cambiar de máquina invalida pieza y página anteriores
                    self._state.update(pieza_activa=None, pagina_despiece=None,
                                       nivel_zoom=1.0, desplazamiento=[0, 0])
                self._state[key] = copy.deepcopy(value)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._state)

    def to_json(self) -> str:
        return json.dumps(self.snapshot(), ensure_ascii=False)

    def reset(self) -> None:
        with self._lock:
            self._state = copy.deepcopy(DEFAULTS)
