"""Análisis de latencia por etapas a partir de ``logs/latency_metrics.jsonl``.

    python scripts/analyze_latency.py [--file logs/latency_metrics.jsonl] [--target 800] [--png logs/latency_hist.png]

Para cada etapa calcula n, media, p50 y p95, marca el cuello de botella
(mayor contribución media al total) y dibuja un histograma por etapa.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from _common import ROOT, percentile

STAGES = [("vad_to_asr_ms", "VAD fin → Whisper"), ("asr_to_llm_ms", "Whisper → 1.er token LLM"),
          ("llm_to_tts_ms", "1.er token → 1.er audio Piper"), ("tts_to_audio_ms", "Piper → altavoz"),
          ("total_ms", "TOTAL fin de voz → audio")]


def load(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


def summarize(rows: list[dict], target: float) -> dict:
    out = {}
    for key, label in STAGES:
        vals = [float(r[key]) for r in rows if r.get(key) is not None]
        out[key] = {"label": label, "n": len(vals), "mean": sum(vals) / len(vals) if vals else None,
                    "p50": percentile(vals, 50), "p95": percentile(vals, 95), "values": vals}
    totals = out["total_ms"]["values"]
    out["_target"] = {"target_ms": target, "under_target": sum(v < target for v in totals), "n": len(totals)}
    parts = {k: v["mean"] for k, v in out.items() if not k.startswith("_") and k != "total_ms" and v["mean"]}
    out["_bottleneck"] = max(parts, key=parts.get) if parts else None
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", type=Path, default=ROOT / "logs" / "latency_metrics.jsonl")
    ap.add_argument("--target", type=float, default=800.0, help="objetivo de latencia total en ms")
    ap.add_argument("--png", type=Path, default=ROOT / "logs" / "latency_hist.png")
    ap.add_argument("--by", choices=["vad", "decision", "tool", "modality"], help="desglosar el total por este campo")
    args = ap.parse_args()
    if not args.file.is_file():
        print(f"No existe {args.file}. Usa el asistente por voz unos cuantos turnos primero.")
        return 1
    rows = load(args.file)
    if not rows:
        print("El fichero no tiene turnos.")
        return 1
    s = summarize(rows, args.target)
    print(f"\nTurnos: {len(rows)}   fichero: {args.file}\n")
    print(f"{'Etapa':<32}{'n':>5}{'media':>10}{'p50':>10}{'p95':>10}   (ms)")
    print("-" * 70)
    fmt = lambda v: f"{v:10.0f}" if v is not None else f"{'—':>10}"
    for key, _ in STAGES:
        st = s[key]
        flag = "  ← cuello de botella" if key == s["_bottleneck"] else ""
        print(f"{st['label']:<32}{st['n']:>5}{fmt(st['mean'])}{fmt(st['p50'])}{fmt(st['p95'])}{flag}")
    t = s["_target"]
    if t["n"]:
        print(f"\nTurnos por debajo de {t['target_ms']:.0f} ms: {t['under_target']}/{t['n']} "
              f"({100 * t['under_target'] / t['n']:.0f} %)")
    if args.by:
        groups: dict[str, list[float]] = {}
        for r in rows:
            if r.get("total_ms") is not None:
                groups.setdefault(str(r.get(args.by)), []).append(float(r["total_ms"]))
        print(f"\nTotal por {args.by}:")
        for g, vals in sorted(groups.items()):
            print(f"  {g:<28} n={len(vals):<4} p50={percentile(vals, 50):7.0f}  p95={percentile(vals, 95):7.0f}")

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("\n(matplotlib no instalado: sin histograma)")
        return 0
    keys = [k for k, _ in STAGES if s[k]["values"]]
    fig, axes = plt.subplots(len(keys), 1, figsize=(8, 2.2 * len(keys)), squeeze=False)
    for ax, key in zip(axes[:, 0], keys):
        st = s[key]
        ax.hist(st["values"], bins=min(30, max(5, len(st["values"]) // 2)), color="#0B57D0", edgecolor="white")
        ax.axvline(st["p50"], color="#146C2E", lw=2, label=f"p50 {st['p50']:.0f} ms")
        ax.axvline(st["p95"], color="#B3261E", lw=2, ls="--", label=f"p95 {st['p95']:.0f} ms")
        if key == "total_ms":
            ax.axvline(args.target, color="#E8710A", lw=2, ls=":", label=f"objetivo {args.target:.0f} ms")
        ax.set_title(st["label"] + ("  (cuello de botella)" if key == s["_bottleneck"] else ""), fontsize=10)
        ax.set_xlabel("ms")
        ax.legend(fontsize=8)
    fig.tight_layout()
    args.png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.png, dpi=120)
    print(f"\nHistograma: {args.png}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
