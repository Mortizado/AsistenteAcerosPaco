"""Evaluación EnergyVAD vs. SileroVAD en limpio y con ruido de taller.

Mide, con el MISMO segmentador que usa la aplicación (prototype.speech.vad):

* falsos positivos por minuto: segmentos detectados en audio sin voz;
* omisiones: frases con voz en las que ningún segmento solapa la referencia;
* latencia añadida: fin del segmento detectado − fin real de la voz (ms);
* coste de CPU por bloque de 32 ms.

Fuentes de audio (combinables):

    python scripts/eval_vad.py --speech data/voz/*.wav --noise data/ruido_nave.wav --snr 10 0
    python scripts/eval_vad.py --manifest corpus.csv        # columnas audio, condition, [start_s, end_s]
    python scripts/eval_vad.py --principal-corpus           # data/corpus de principal.corpus_voz

Con ``--speech`` cada WAV limpio se evalúa en limpio y mezclado con ruido de
taller a cada SNR. Si no se pasa ``--noise`` se genera ruido de taller
sintético (zumbido de motor + ruido marrón + golpes impulsivos). La referencia
de fin de voz se obtiene del WAV limpio (energía > −35 dB del máximo) o de las
columnas ``start_s``/``end_s`` del manifiesto. Resultado: ``logs/eval_vad.csv``.
"""

from __future__ import annotations

import argparse
import csv
import glob
import time
from pathlib import Path

import numpy as np

from _common import ROOT, load_manifest, percentile, principal_corpus_manifest, read_wav_mono16k

from prototype.config import load_config
from prototype.speech.vad import Segmenter, create_vad

SR, BLOCK = 16000, 512


def workshop_noise(seconds: float, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    hum = sum(0.3 / k * np.sin(2 * np.pi * 50 * k * t + rng.uniform(0, 6)) for k in range(1, 8))
    brown = np.cumsum(rng.standard_normal(n))
    brown = brown - np.convolve(brown, np.ones(2000) / 2000, mode="same")
    brown /= np.max(np.abs(brown)) + 1e-9
    hits = np.zeros(n)
    for start in rng.integers(0, max(1, n - 4000), size=max(1, int(seconds / 1.7))):
        dur = int(rng.integers(600, 3000))
        hits[start:start + dur] += rng.standard_normal(dur) * np.exp(-np.arange(dur) / (dur / 5)) * rng.uniform(1, 3)
    x = 0.5 * hum + 0.6 * brown + hits
    return (x / (np.max(np.abs(x)) + 1e-9)).astype(np.float32)


def mix(speech: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    if len(noise) < len(speech):
        noise = np.tile(noise, int(np.ceil(len(speech) / len(noise))))
    noise = noise[:len(speech)]
    p_s = np.mean(speech[np.abs(speech) > 0.01 * np.max(np.abs(speech))] ** 2) + 1e-12
    p_n = np.mean(noise ** 2) + 1e-12
    gain = np.sqrt(p_s / (p_n * 10 ** (snr_db / 10)))
    out = speech + gain * noise
    return (out / max(1.0, np.max(np.abs(out)))).astype(np.float32)


def reference_span(clean: np.ndarray) -> tuple[float, float] | None:
    blocks = len(clean) // BLOCK
    if blocks == 0:
        return None
    rms = np.sqrt(np.mean(clean[:blocks * BLOCK].reshape(blocks, BLOCK) ** 2, axis=1))
    on = np.flatnonzero(20 * np.log10(rms + 1e-9) > 20 * np.log10(rms.max() + 1e-9) - 35)
    if not len(on):
        return None
    return on[0] * BLOCK / SR, (on[-1] + 1) * BLOCK / SR


def run_vad(audio: np.ndarray, cfg, backend: str):
    vad = create_vad(cfg, backend)
    vad.reset()
    seg = Segmenter.from_config(cfg, backend)
    # 1 s de silencio al final para que el segmentador pueda cerrar
    audio = np.concatenate([audio, np.zeros(SR, np.float32)])
    segments, t_cpu = [], 0.0
    block_s = BLOCK / SR
    for i in range(0, len(audio) - BLOCK + 1, BLOCK):
        block = audio[i:i + BLOCK]
        t0 = time.perf_counter()
        prob = vad.prob(block)
        t_cpu += time.perf_counter() - t0
        for ev in seg.process(block, prob):
            if ev.kind == "end":
                start = ev.info["start_index"] * block_s
                segments.append({"start": start, "last_voiced": (ev.info["last_voiced_index"] + 1) * block_s,
                                 "decided": (ev.block_index + 1) * block_s})
    n_blocks = max(1, len(audio) // BLOCK)
    return segments, 1000 * t_cpu / n_blocks


def evaluate(item: dict, cfg, backend: str) -> dict:
    audio, ref = item["audio_data"], item.get("span")
    segments, cpu_ms = run_vad(audio, cfg, backend)
    dur_min = len(audio) / SR / 60
    row = {"file": item["name"], "condition": item["condition"], "backend": backend, "has_speech": ref is not None,
           "segments": len(segments), "cpu_ms_per_block": round(cpu_ms, 3), "duration_s": round(len(audio) / SR, 2)}
    if ref is None:
        row.update(false_positives=len(segments), fp_per_min=round(len(segments) / dur_min, 2), miss=None,
                   end_delay_ms=None, decision_delay_ms=None)
        return row
    start, end = ref
    hits = [s for s in segments if s["start"] < end and s["decided"] > start]
    row["false_positives"] = len(segments) - len(hits)
    row["fp_per_min"] = round(row["false_positives"] / dur_min, 2)
    row["miss"] = int(not hits)
    if hits:
        last = max(hits, key=lambda s: s["decided"])
        row["end_delay_ms"] = round(1000 * (last["last_voiced"] - end), 1)      # precisión del fin de voz
        row["decision_delay_ms"] = round(1000 * (last["decided"] - end), 1)     # latencia añadida al turno
    else:
        row["end_delay_ms"] = row["decision_delay_ms"] = None
    return row


def build_items(args) -> list[dict]:
    items = []
    noise = read_wav_mono16k(Path(args.noise)) if args.noise else None
    for pattern in args.speech or []:
        for path in sorted(glob.glob(pattern)):
            clean = read_wav_mono16k(Path(path))
            span = reference_span(clean)
            items.append({"name": Path(path).name, "condition": "limpio", "audio_data": clean, "span": span})
            for snr in args.snr:
                nz = noise if noise is not None else workshop_noise(len(clean) / SR + 1, seed=len(items))
                items.append({"name": Path(path).name, "condition": f"ruido_{snr:g}dB", "audio_data": mix(clean, nz, snr),
                              "span": span})
    if args.speech and not args.no_noise_only:
        nz = noise if noise is not None else workshop_noise(60, seed=99)
        items.append({"name": "solo_ruido", "condition": "solo_ruido", "audio_data": nz[:60 * SR], "span": None})
    rows = []
    if args.manifest:
        rows += load_manifest(Path(args.manifest))
    if args.principal_corpus:
        rows += principal_corpus_manifest(ROOT / "data" / "corpus")
    for r in rows:
        audio = read_wav_mono16k(Path(r["audio"]))
        if r.get("start_s") and r.get("end_s"):
            span = (float(r["start_s"]), float(r["end_s"]))
        elif str(r.get("has_speech", "1")).strip() in ("0", "false", "no"):
            span = None
        else:
            span = reference_span(audio) if r["condition"] in ("silencio", "limpio") else None
            if span is None and r.get("reference"):
                span = reference_span(audio)
        items.append({"name": Path(r["audio"]).name, "condition": r["condition"], "audio_data": audio, "span": span})
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--speech", nargs="*", help="WAV limpios con voz (admite comodines)")
    ap.add_argument("--noise", help="WAV de ruido de taller real (si no, se sintetiza)")
    ap.add_argument("--snr", nargs="*", type=float, default=[10.0, 0.0], help="SNR de mezcla en dB")
    ap.add_argument("--manifest", help="CSV con audio, condition y opcional start_s/end_s/has_speech")
    ap.add_argument("--principal-corpus", action="store_true", help="usar data/corpus de principal.corpus_voz")
    ap.add_argument("--no-noise-only", action="store_true", help="no añadir 60 s de solo ruido")
    ap.add_argument("--backends", nargs="*", default=["energy", "silero"])
    ap.add_argument("--out", type=Path, default=ROOT / "logs" / "eval_vad.csv")
    args = ap.parse_args()
    if not (args.speech or args.manifest or args.principal_corpus):
        default = [str(p) for p in (ROOT / "data").glob("*.wav")]
        if not default:
            ap.error("indica --speech, --manifest o --principal-corpus")
        print(f"Sin entradas: uso los WAV de data/ ({len(default)}) como voz limpia de ejemplo.")
        args.speech = default
    cfg = load_config()
    items = build_items(args)
    rows = []
    for backend in args.backends:
        try:
            create_vad(cfg, backend)
        except Exception as exc:
            print(f"{backend}: no disponible ({exc})")
            continue
        for item in items:
            rows.append(evaluate(item, cfg, backend))
    if not rows:
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'VAD':<8}{'condición':<14}{'n':>4}{'FP/min':>9}{'omis.':>7}{'fin p50':>9}{'decisión p50':>14}{'p95':>8}{'CPU/bloque':>12}")
    print("-" * 85)
    for backend in args.backends:
        for cond in dict.fromkeys(r["condition"] for r in rows):
            sel = [r for r in rows if r["backend"] == backend and r["condition"] == cond]
            if not sel:
                continue
            minutes = sum(r["duration_s"] for r in sel) / 60
            fp = sum(r["false_positives"] for r in sel) / minutes if minutes else 0
            speech = [r for r in sel if r["has_speech"]]
            miss = f"{sum(r['miss'] for r in speech)}/{len(speech)}" if speech else "—"
            ends = [r["end_delay_ms"] for r in speech if r["end_delay_ms"] is not None]
            dec = [r["decision_delay_ms"] for r in speech if r["decision_delay_ms"] is not None]
            f = lambda v: f"{v:.0f}" if v is not None else "—"
            print(f"{backend:<8}{cond:<14}{len(sel):>4}{fp:>9.2f}{miss:>7}{f(percentile(ends, 50)):>9}"
                  f"{f(percentile(dec, 50)):>14}{f(percentile(dec, 95)):>8}{sum(r['cpu_ms_per_block'] for r in sel) / len(sel):>10.2f}ms")
    print(f"\nDetalle por fichero: {args.out}")
    print("decisión = fin de voz real → el VAD cierra el segmento (latencia que añade al turno, incluye end_silence_ms)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
