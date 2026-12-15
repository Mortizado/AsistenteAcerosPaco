"""Telemetría de latencia por turno (``time.perf_counter``).

Marcas registradas por turno (todas en segundos de ``perf_counter``):

* ``t_speech_end``      fin de voz detectado por el VAD
* ``t_asr_done``        fin de la transcripción Whisper
* ``t_llm_first_token`` primer token útil del LLM (texto o *tool call*)
* ``t_tts_first_chunk`` primer fragmento de audio generado por Piper
* ``t_first_audio_out`` primer bloque de voz entregado al altavoz

Cada turno se escribe como una línea JSON en ``logs/latency_metrics.jsonl``
con las marcas relativas a ``t_speech_end`` (ms) y las duraciones por etapa.
Es instrumentación transversal: no participa en la lógica de interacción.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MARKS = ("t_speech_end", "t_asr_done", "t_llm_first_token", "t_tts_first_chunk", "t_first_audio_out")
STAGES = {
    "vad_to_asr_ms": ("t_speech_end", "t_asr_done"),
    "asr_to_llm_ms": ("t_asr_done", "t_llm_first_token"),
    "llm_to_tts_ms": ("t_llm_first_token", "t_tts_first_chunk"),
    "tts_to_audio_ms": ("t_tts_first_chunk", "t_first_audio_out"),
    "total_ms": ("t_speech_end", "t_first_audio_out"),
}


class LatencyTracker:
    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self._turns: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        # Turnos ya volcados o descartados: las marcas tardías (p. ej. cada bloque de
        # audio posterior al primero) no deben crear un registro nuevo.
        self._closed: deque[str] = deque(maxlen=256)

    def mark(self, turn_id: str | None, name: str, value: float | None = None, *, first_only: bool = True) -> None:
        if not turn_id:
            return
        with self._lock:
            if turn_id in self._closed:
                return
            turn = self._turns.setdefault(turn_id, {"marks": {}, "meta": {}})
            if first_only and name in turn["marks"]:
                return
            turn["marks"][name] = time.perf_counter() if value is None else value
        if name == "t_first_audio_out":
            self.flush(turn_id)

    def meta(self, turn_id: str | None, **values: Any) -> None:
        if not turn_id:
            return
        with self._lock:
            if turn_id in self._closed:
                return
            self._turns.setdefault(turn_id, {"marks": {}, "meta": {}})["meta"].update(values)

    def record(self, turn_id: str) -> dict[str, Any] | None:
        with self._lock:
            turn = self._turns.get(turn_id)
            if turn is None:
                return None
            marks = dict(turn["marks"])
            meta = dict(turn["meta"])
        base = marks.get("t_speech_end") or min(marks.values(), default=None)
        row: dict[str, Any] = {"turn_id": turn_id, "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               **meta}
        for m in MARKS:
            row[m + "_ms"] = round((marks[m] - base) * 1000, 1) if m in marks and base is not None else None
        for stage, (a, b) in STAGES.items():
            row[stage] = round((marks[b] - marks[a]) * 1000, 1) if a in marks and b in marks else None
        return row

    def flush(self, turn_id: str) -> dict[str, Any] | None:
        row = self.record(turn_id)
        with self._lock:
            self._turns.pop(turn_id, None)
            self._closed.append(turn_id)
        if row is None or self.path is None:
            return row
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock, self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            pass
        return row

    def discard(self, turn_id: str | None) -> None:
        with self._lock:
            self._turns.pop(turn_id or "", None)
            if turn_id:
                self._closed.append(turn_id)
