"""Carga de la configuración centralizada (``prototype/config.json``).

Todos los umbrales, modelos, timeouts y rutas viven en ese único fichero.
Se permite sobrescribir valores con variables de entorno ``PACO__SECCION__CLAVE``
(p. ej. ``PACO__LLM__BACKEND=openai``) para pruebas sin editar el JSON.
Las claves de API nunca se guardan aquí: el JSON solo indica el *nombre* de la
variable de entorno que la contiene.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent
DEFAULT_CONFIG_PATH = PACKAGE_DIR / "config.json"


class Config:
    """Acceso por rutas con puntos: ``cfg.get("confidence.c_min")``."""

    def __init__(self, data: dict[str, Any], source: Path | None = None):
        self._data = data
        self.source = source

    # -- acceso ---------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def __getitem__(self, dotted: str) -> Any:
        sentinel = object()
        value = self.get(dotted, sentinel)
        if value is sentinel:
            raise KeyError(f"Falta la clave de configuración '{dotted}'")
        return value

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self._data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    def path(self, dotted: str) -> Path:
        """Devuelve una ruta absoluta a partir de una clave de ``paths``."""
        raw = Path(self[dotted])
        return raw if raw.is_absolute() else PROJECT_ROOT / raw

    def copy(self) -> "Config":
        return Config(copy.deepcopy(self._data), self.source)

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)

    # -- validación -------------------------------------------------------
    def validate(self) -> list[str]:
        errors: list[str] = []
        c_min, c_max = self.get("confidence.c_min"), self.get("confidence.c_max")
        if not (isinstance(c_min, (int, float)) and isinstance(c_max, (int, float)) and 0 <= c_min < c_max <= 1):
            errors.append("confidence: se requiere 0 <= c_min < c_max <= 1")
        if self.get("vad.backend") not in ("silero", "energy"):
            errors.append("vad.backend debe ser 'silero' o 'energy'")
        if self.get("audio.anti_echo_mode") not in ("mute_vad_on_tts", "headset_full_duplex"):
            errors.append("audio.anti_echo_mode debe ser 'mute_vad_on_tts' o 'headset_full_duplex'")
        if self.get("llm.backend") not in ("ollama", "openai"):
            errors.append("llm.backend debe ser 'ollama' u 'openai'")
        if self.get("audio.sample_rate") != 16000 or self.get("audio.channels") != 1:
            errors.append("audio: el pipeline exige 16 kHz mono")
        for key in ("dialogue.max_nomatch", "dialogue.max_noinput"):
            if not isinstance(self.get(key), int) or self.get(key) < 1:
                errors.append(f"{key} debe ser un entero >= 1")
        return errors


def _coerce(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def load_config(path: str | os.PathLike | None = None) -> Config:
    source = Path(path) if path else Path(os.environ.get("PACO_CONFIG", DEFAULT_CONFIG_PATH))
    with open(source, encoding="utf-8") as fh:
        data = json.load(fh)
    cfg = Config(data, source)
    for name, value in os.environ.items():
        if name.startswith("PACO__"):
            dotted = ".".join(p.lower() for p in name[len("PACO__"):].split("__"))
            cfg.set(dotted, _coerce(value))
    return cfg
