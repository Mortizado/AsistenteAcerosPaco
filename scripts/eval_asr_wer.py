"""WER (jiwer), acierto en entidades críticas y propuesta de c_min / c_max.

    python scripts/eval_asr_wer.py --manifest corpus.csv          # audio, reference, [condition]
    python scripts/eval_asr_wer.py --principal-corpus             # data/corpus de principal.corpus_voz
    python scripts/eval_asr_wer.py --principal-corpus --apply     # escribe c_min/c_max en config.json

Usa la misma cadena que la aplicación: segmentador VAD (backend de config) →
faster-whisper con ``initial_prompt`` del catálogo → confianza EMMA.

Entidades críticas por frase: máquinas y piezas del catálogo (con alias y
tolerancia fonética) y cantidades/tiempos (cifras y numerales).

Calibración: con cada frase etiquetada como correcta (WER 0 o todas las
entidades bien) o errónea, se busca el par (c_min, c_max) que minimiza
``coste = 5·errores_aceptados + 2·correctas_rechazadas + 1·confirmaciones``
con la restricción de que los errores aceptados sin confirmar no superen el
``--max-accepted-error`` (2 % por defecto). Las acciones irreversibles se
confirman SIEMPRE, sea cual sea el umbral.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from _common import ROOT, load_manifest, normalize_text, numbers_in, principal_corpus_manifest, read_wav_mono16k

from prototype.config import DEFAULT_CONFIG_PATH, load_config
from prototype.data_component import DataComponent
from prototype.speech.vad import Segmenter, create_vad


def vad_segment(audio: np.ndarray, cfg) -> np.ndarray | None:
    vad, seg = create_vad(cfg), Segmenter.from_config(cfg)
    vad.reset()
    pieces = []
    padded = np.concatenate([audio, np.zeros(16000, np.float32)])
    for i in range(0, len(padded) - 512 + 1, 512):
        block = padded[i:i + 512]
        for ev in seg.process(block, vad.prob(block)):
            if ev.kind == "end":
                pieces.append(ev.audio)
    return np.concatenate(pieces) if pieces else None


def entities(text: str, data: DataComponent) -> dict[str, set]:
    machines, parts = data.mentions(text)
    return {"maquina": machines, "pieza": parts, "cantidad": set(numbers_in(text))}


def simulate(samples: list[tuple[float, bool]], c_min: float, c_max: float) -> dict:
    rejected = confirmed = accepted = acc_err = rej_ok = 0
    for conf, ok in samples:
        if conf < c_min:
            rejected += 1
            rej_ok += ok
        elif conf < c_max:
            confirmed += 1
        else:
            accepted += 1
            acc_err += not ok
    n = len(samples) or 1
    return {"c_min": c_min, "c_max": c_max, "rechazadas": rejected, "confirmadas": confirmed, "aceptadas": accepted,
            "errores_aceptados": acc_err, "correctas_rechazadas": rej_ok,
            "tasa_error_aceptado": acc_err / n, "coste": 5 * acc_err + 2 * rej_ok + confirmed}


def calibrate(samples, max_err: float) -> dict | None:
    best = None
    for a in np.arange(0.20, 0.80, 0.05):
        for b in np.arange(a + 0.05, 1.0001, 0.05):
            r = simulate(samples, round(float(a), 2), round(float(b), 2))
            if r["tasa_error_aceptado"] > max_err:
                continue
            if best is None or (r["coste"], -r["aceptadas"]) < (best["coste"], -best["aceptadas"]):
                best = r
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", help="CSV con audio, reference y opcional condition")
    ap.add_argument("--principal-corpus", action="store_true")
    ap.add_argument("--no-vad", action="store_true", help="transcribir el WAV completo sin segmentar")
    ap.add_argument("--max-accepted-error", type=float, default=0.02)
    ap.add_argument("--apply", action="store_true", help="guardar la propuesta en prototype/config.json")
    ap.add_argument("--out", type=Path, default=ROOT / "logs" / "eval_asr.csv")
    args = ap.parse_args()
    try:
        import jiwer
    except ImportError:
        ap.error("instala jiwer: pip install jiwer")

    rows = []
    if args.manifest:
        rows += load_manifest(Path(args.manifest))
    if args.principal_corpus:
        rows += principal_corpus_manifest(ROOT / "data" / "corpus")
    if not rows:
        ap.error("no hay audios: usa --manifest o --principal-corpus")

    cfg = load_config()
    data = DataComponent(cfg.path("paths.catalog"), ROOT / "logs" / "_eval.sqlite3", cfg.path("paths.blueprints_dir"))
    from prototype.speech.asr import WhisperASR

    asr = WhisperASR(cfg, data.vocabulary())
    asr.load()
    asr.warmup()

    results = []
    for r in rows:
        audio = read_wav_mono16k(Path(r["audio"]))
        segment = audio if args.no_vad else vad_segment(audio, cfg)
        res = asr.transcribe(segment) if segment is not None else None
        hyp = res["text"] if res else ""
        conf = res["confidence"] if res else 0.0
        ref_n, hyp_n = normalize_text(r["reference"]), normalize_text(hyp)
        m = jiwer.process_words(ref_n or "∅", hyp_n or "")
        e_ref, e_hyp = entities(r["reference"], data), entities(hyp, data)
        ent = {k: (e_ref[k] == e_hyp[k]) if e_ref[k] else None for k in e_ref}
        ok = (m.wer == 0) or (all(v for v in ent.values() if v is not None) and any(v is not None for v in ent.values()))
        results.append({"audio": str(r["audio"]), "condition": r["condition"], "reference": r["reference"],
                        "hypothesis": hyp, "confidence": round(conf, 4), "asr_ms": res["asr_ms"] if res else None,
                        "wer": round(m.wer, 4), "sub": m.substitutions, "del": m.deletions, "ins": m.insertions,
                        "ref_words": len(ref_n.split()), "ok": ok,
                        **{f"ent_{k}": v for k, v in ent.items()}})
        print(f"[{r['condition']}] c={conf:.2f} WER={m.wer:.2f}  «{r['reference']}» → «{hyp}»")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)

    print(f"\n{'condición':<14}{'n':>4}{'WER':>8}{'máquina':>10}{'pieza':>8}{'cantidad':>10}{'conf. media':>13}")
    print("-" * 67)
    for cond in dict.fromkeys(x["condition"] for x in results):
        sel = [x for x in results if x["condition"] == cond]
        words = sum(x["ref_words"] for x in sel) or 1
        wer = sum(x["sub"] + x["del"] + x["ins"] for x in sel) / words  # WER agregado (micro)
        acc = lambda k: (lambda v: f"{100 * sum(v) / len(v):.0f} %" if v else "—")(
            [x[f"ent_{k}"] for x in sel if x[f"ent_{k}"] is not None])
        print(f"{cond:<14}{len(sel):>4}{100 * wer:>7.1f}%{acc('maquina'):>10}{acc('pieza'):>8}{acc('cantidad'):>10}"
              f"{np.mean([x['confidence'] for x in sel]):>13.2f}")

    samples = [(x["confidence"], bool(x["ok"])) for x in results]
    current = simulate(samples, cfg["confidence.c_min"], cfg["confidence.c_max"])
    best = calibrate(samples, args.max_accepted_error)
    show = lambda r: (f"c_min={r['c_min']:.2f} c_max={r['c_max']:.2f} · rechaza {r['rechazadas']} · confirma "
                      f"{r['confirmadas']} · acepta {r['aceptadas']} (errores aceptados {r['errores_aceptados']}, "
                      f"correctas rechazadas {r['correctas_rechazadas']}) · coste {r['coste']}")
    print("\nUmbrales actuales :", show(current))
    if best is None:
        print(f"Ningún par cumple error aceptado ≤ {100 * args.max_accepted_error:.0f} %: sube c_max o mejora el ASR.")
        return 0
    print("Propuesta óptima  :", show(best))
    if len(samples) < 60:
        print(f"Aviso: solo {len(samples)} frases; con menos de ~60 la propuesta es orientativa.")
    if args.apply:
        conf_path = DEFAULT_CONFIG_PATH
        raw = json.loads(conf_path.read_text(encoding="utf-8"))
        raw["confidence"].update(c_min=best["c_min"], c_max=best["c_max"])
        conf_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Guardado en {conf_path}")
    print(f"\nDetalle: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
