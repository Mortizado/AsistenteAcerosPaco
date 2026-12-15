"""Utilidades compartidas por los scripts (rutas, lectura de WAV, normalización)."""

from __future__ import annotations

import csv
import re
import sys
import unicodedata
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NUMERALS = {"cero": "0", "uno": "1", "una": "1", "un": "1", "dos": "2", "tres": "3", "cuatro": "4", "cinco": "5",
            "seis": "6", "siete": "7", "ocho": "8", "nueve": "9", "diez": "10", "once": "11", "doce": "12",
            "quince": "15", "veinte": "20", "treinta": "30", "cuarenta": "40", "cincuenta": "50",
            "sesenta": "60", "noventa": "90", "cien": "100"}


def read_wav_mono16k(path: Path) -> np.ndarray:
    """WAV PCM16 → float32 mono a 16 kHz (re-muestrea linealmente si hace falta)."""
    with wave.open(str(path), "rb") as wf:
        sr, ch, width = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if width != 2:
        raise ValueError(f"{path.name}: se requiere PCM de 16 bits")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        n = int(len(x) * 16000 / sr)
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


def normalize_text(text: str) -> str:
    """Minúsculas, sin puntuación ni tildes (se conserva la ñ), numerales → cifras."""
    text = text.casefold().replace("ñ", "\0")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).replace("\0", "ñ")
    text = re.sub(r"[^\wñ\s]", " ", text)
    return " ".join(NUMERALS.get(w, w) for w in text.split())


def numbers_in(text: str) -> list[str]:
    return re.findall(r"\d+", normalize_text(text))


def load_manifest(path: Path) -> list[dict]:
    """CSV con columnas audio|archivo|ruta, reference|referencia|frase y opcional condition|ambiente."""
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            audio = r.get("audio") or r.get("archivo") or r.get("ruta") or r.get("path")
            ref = r.get("reference") or r.get("referencia") or r.get("frase") or ""
            cond = r.get("condition") or r.get("ambiente") or r.get("condicion") or "sin_etiqueta"
            if not audio:
                continue
            p = Path(audio)
            rows.append({"audio": p if p.is_absolute() else (path.parent / p), "reference": ref, "condition": cond,
                         **{k: v for k, v in r.items() if k not in ("audio", "reference", "condition")}})
    return rows


def principal_corpus_manifest(root: Path) -> list[dict]:
    """Corpus grabado con ``python -m principal.corpus_voz`` (data/corpus/P?/ambiente/NN.wav)."""
    from principal.corpus_voz import muestras  # import perezoso: módulo heredado del Hito 1/2

    rows = []
    for persona, ambiente, n, frase, wav in muestras(root):
        if Path(wav).is_file():
            rows.append({"audio": Path(wav), "reference": frase, "condition": ambiente, "speaker": persona, "n": n})
    return rows


def percentile(values: list[float], q: float) -> float | None:
    return float(np.percentile(values, q)) if values else None
