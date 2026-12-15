"""Reconocimiento de voz local con faster-whisper y confianza EMMA.

Medidas antialucinación:

* solo se invoca con segmentos ya validados por el VAD (nunca con silencio);
* idioma fijado (``language="es"``) y ``condition_on_previous_text=False``;
* se descartan segmentos con ``no_speech_prob`` alto y ``avg_logprob`` bajo,
  y frases típicas alucinadas (lista negra configurable);
* ``initial_prompt`` con el vocabulario del catálogo, regenerado
  dinámicamente a partir del DataComponent (sin ``hotwords``: en pruebas con
  audio real bajaban la confianza en frases limpias e inducían bucles);
* ``repetition_penalty`` + ``max_new_tokens`` y un detector de bucles en
  código: una alucinación repetitiva ("un piso, un piso, un piso…") recibe
  confianza alta de Whisper, así que se le hunde la confianza → *nomatch*.

Confianza: media de ``exp(avg_logprob)`` de los segmentos, ponderada por su
duración (≈ probabilidad media por token), en [0, 1].
"""

from __future__ import annotations

import difflib
import logging
import math
import os
import time
from pathlib import Path
from typing import Any

import numpy as np

from ..data_component import normalize

log = logging.getLogger("paco.asr")


def _local_snapshot(model: str) -> str | None:
    """Ruta del modelo en la caché de HuggingFace para cargarlo sin red."""
    cache = Path(os.environ.get("HF_HUB_CACHE", Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"))
    repo = cache / f"models--Systran--faster-whisper-{model}"
    ref = repo / "refs" / "main"
    if ref.is_file():
        snap = repo / "snapshots" / ref.read_text(encoding="utf-8").strip()
        if (snap / "model.bin").is_file():
            return str(snap)
    return None


def is_repetition_loop(text: str) -> bool:
    """Alucinación típica de Whisper: el mismo n-grama repetido muchas veces."""
    words = normalize(text).split()
    if len(words) < 8:
        return False
    for n in (1, 2, 3):
        grams = [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]
        if grams and len(set(grams)) / len(grams) < 0.4:
            return True
    return False


def build_initial_prompt(vocabulary: list[str]) -> str:
    terms = ", ".join(dict.fromkeys(vocabulary))
    return (f"Paco, taller de Aceros Paco. {terms}. Par de apriete, newton metro, referencia, "
            "stock, repuesto, despiece, hoja, zoom, incidencia, gravedad, parte de trabajo, minutos.")


class WhisperASR:
    def __init__(self, cfg, vocabulary: list[str], forms: dict[str, str] | None = None):
        self.cfg = cfg
        self.language = cfg.get("asr.language", "es")
        self.beam_size = int(cfg.get("asr.beam_size", 1))
        self.no_speech_threshold = float(cfg.get("asr.no_speech_threshold", 0.6))
        self.log_prob_threshold = float(cfg.get("asr.log_prob_threshold", -1.0))
        self.min_segment_ms = int(cfg.get("asr.min_segment_ms", 300))
        self.blacklist = [normalize(b) for b in cfg.get("asr.hallucination_blacklist", [])]
        self.model_name = cfg.get("asr.model", "base")
        self.set_vocabulary(vocabulary, forms)
        self._model = None

    def set_vocabulary(self, vocabulary: list[str], forms: dict[str, str] | None = None) -> None:
        self.vocabulary = list(vocabulary)
        self.initial_prompt = build_initial_prompt(self.vocabulary)
        self._forms = {normalize(v): v for v in self.vocabulary}
        self._forms.update(forms or {})
        self._forms_by_len: dict[int, list[str]] = {}
        for f in self._forms:
            self._forms_by_len.setdefault(len(f.split()), []).append(f)

    def load(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            source = _local_snapshot(self.model_name) or self.model_name
            t0 = time.perf_counter()
            self._model = WhisperModel(source, device=self.cfg.get("asr.device", "cpu"),
                                       compute_type=self.cfg.get("asr.compute_type", "int8"))
            log.info("Whisper '%s' cargado en %.1f s", self.model_name, time.perf_counter() - t0)
        return self._model

    def warmup(self) -> None:
        self.transcribe(np.zeros(16000, dtype=np.float32) + 1e-4, force=True)

    def transcribe(self, audio: np.ndarray, *, force: bool = False) -> dict[str, Any] | None:
        if not force and len(audio) < self.min_segment_ms * 16:
            return None
        model = self.load()
        t0 = time.perf_counter()
        segments, _info = model.transcribe(
            np.asarray(audio, dtype=np.float32), language=self.language, task="transcribe",
            beam_size=self.beam_size, initial_prompt=self.initial_prompt,
            condition_on_previous_text=False, vad_filter=False, without_timestamps=True,
            repetition_penalty=float(self.cfg.get("asr.repetition_penalty", 1.1)),
            max_new_tokens=int(self.cfg.get("asr.max_new_tokens", 64)),
            no_speech_threshold=self.no_speech_threshold, log_prob_threshold=self.log_prob_threshold,
            temperature=[0.0, 0.2])
        kept, weights, probs = [], [], []
        for seg in segments:
            if seg.no_speech_prob > self.no_speech_threshold and seg.avg_logprob < self.log_prob_threshold:
                continue
            text = seg.text.strip()
            if not text:
                continue
            kept.append(text)
            weights.append(max(1e-3, seg.end - seg.start))
            probs.append(math.exp(seg.avg_logprob) * (1.0 - 0.5 * seg.no_speech_prob))
        elapsed = (time.perf_counter() - t0) * 1000
        text = " ".join(kept).strip()
        if not text or normalize(text) in self.blacklist or not any(c.isalpha() for c in text):
            return None
        confidence = float(np.clip(np.average(probs, weights=weights), 0.0, 1.0))
        looped = is_repetition_loop(text)
        if looped:
            confidence *= 0.25
            log.info("Bucle de repetición de Whisper detectado; confianza hundida: %s", text[:60])
        return {"text": text, "confidence": confidence, "alternatives": self._alternatives(text, confidence),
                "asr_ms": round(elapsed, 1), "model": f"faster-whisper:{self.model_name}", "loop": looped}

    def _alternatives(self, text: str, confidence: float) -> list[dict[str, Any]]:
        """Alternativa EMMA con los términos del catálogo corregidos.

        Se comparan n-gramas (3, 2, 1 palabras) solo con formas del catálogo del
        mismo número de palabras (nombres, plurales y alias), para no "comerse"
        artículos: "de la sisalla" → "de la Cizalla".
        """
        words = text.split()
        norm = [normalize(w) for w in words]
        stop = {"el", "la", "los", "las", "de", "del", "un", "una", "y", "a", "en", "al", "que", "me"}

        def find(i: int) -> tuple[int, str] | None:
            for n in (3, 2, 1):                          # 1.º coincidencias exactas
                gram = " ".join(norm[i:i + n])
                if i + n <= len(words) and gram in self._forms:
                    return n, gram
            if norm[i] in stop:                          # nunca empezar un n-grama difuso por artículo
                return None
            for n in (3, 2, 1):                          # 2.º difusas, mismo número de palabras
                gram = " ".join(norm[i:i + n])
                if i + n > len(words) or len(gram) < 5:
                    continue
                hit = difflib.get_close_matches(gram, self._forms_by_len.get(n, []), n=1, cutoff=0.8 if n > 1 else 0.7)
                if hit:
                    return n, hit[0]
            return None

        out, i, changed = [], 0, False
        while i < len(words):
            found = find(i)
            if found is None:
                out.append(words[i])
                i += 1
                continue
            n, form = found
            target = self._forms[form]
            changed |= normalize(target) != " ".join(norm[i:i + n])
            out.append(target)
            i += n
        if not changed:
            return []
        return [{"tokens": " ".join(out), "confidence": round(confidence * 0.9, 4), "source": "catalog-correction"}]
