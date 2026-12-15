"""Representación W3C EMMA (serializada como JSON) de las interpretaciones.

Estructura producida por todos los componentes de modalidad::

    {
      "emma": {
        "version": "2.0",
        "interpretation": {
          "id": "int-…",
          "modality": "voice" | "gui" | "keyboard" | "gesture",
          "medium": "acoustic" | "tactile" | "visual",
          "mode": "voice" | "pointer" | "keys" | "gesture",
          "function": "dialog",
          "confidence": 0.0-1.0,
          "timestamp": "ISO-8601 UTC",
          "start": epoch_ms, "end": epoch_ms,
          "lang": "es",
          "tokens": "texto reconocido",
          "process": "faster-whisper:base",
          "intent": {"tool": "...", "args": {...}} | null,
          "alternatives": [{"tokens": "...", "confidence": 0.7}],
          "info": {...}            # metadatos libres (turn_id, latencias…)
        }
      }
    }
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any

EMMA_VERSION = "2.0"
MODALITIES = {"voice": ("acoustic", "voice"), "gui": ("tactile", "pointer"),
              "keyboard": ("tactile", "keys"), "gesture": ("visual", "gesture")}


def make_emma(*, modality: str, confidence: float, tokens: str = "",
              intent: dict[str, Any] | None = None,
              alternatives: list[dict[str, Any]] | None = None,
              start_ms: int | None = None, end_ms: int | None = None,
              process: str = "", lang: str = "es",
              info: dict[str, Any] | None = None) -> dict[str, Any]:
    if modality not in MODALITIES:
        raise ValueError(f"Modalidad EMMA desconocida: {modality}")
    medium, mode = MODALITIES[modality]
    now_ms = int(time.time() * 1000)
    return {
        "emma": {
            "version": EMMA_VERSION,
            "interpretation": {
                "id": f"int-{uuid.uuid4().hex[:10]}",
                "modality": modality,
                "medium": medium,
                "mode": mode,
                "function": "dialog",
                "confidence": round(max(0.0, min(1.0, float(confidence))), 4),
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "start": start_ms if start_ms is not None else now_ms,
                "end": end_ms if end_ms is not None else now_ms,
                "lang": lang,
                "tokens": tokens,
                "process": process,
                "intent": intent,
                "alternatives": list(alternatives or []),
                "info": dict(info or {}),
            },
        }
    }


REQUIRED = ("id", "modality", "confidence", "timestamp", "alternatives", "tokens")


def validate_emma(doc: Any) -> list[str]:
    """Devuelve la lista de errores (vacía si el documento es válido)."""
    errors: list[str] = []
    if not isinstance(doc, dict) or "emma" not in doc:
        return ["falta el nodo raíz 'emma'"]
    interp = doc["emma"].get("interpretation") if isinstance(doc["emma"], dict) else None
    if not isinstance(interp, dict):
        return ["falta 'emma.interpretation'"]
    for key in REQUIRED:
        if key not in interp:
            errors.append(f"falta '{key}'")
    conf = interp.get("confidence")
    if not isinstance(conf, (int, float)) or not 0.0 <= conf <= 1.0:
        errors.append("'confidence' debe estar en [0, 1]")
    if interp.get("modality") not in MODALITIES:
        errors.append("'modality' no válida")
    if not isinstance(interp.get("alternatives"), list):
        errors.append("'alternatives' debe ser una lista")
    else:
        for alt in interp["alternatives"]:
            if not isinstance(alt, dict) or "confidence" not in alt:
                errors.append("cada alternativa necesita 'confidence'")
    intent = interp.get("intent")
    if intent is not None and (not isinstance(intent, dict) or "tool" not in intent):
        errors.append("'intent' debe tener 'tool'")
    try:
        datetime.fromisoformat(str(interp.get("timestamp")))
    except ValueError:
        errors.append("'timestamp' no es ISO-8601")
    return errors


def interpretation(doc: dict[str, Any]) -> dict[str, Any]:
    return doc["emma"]["interpretation"]
