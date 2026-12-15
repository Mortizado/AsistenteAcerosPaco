"""Punto de entrada: ``python -m prototype [opciones]``.

Siempre ejecuta primero la autocomprobación; si falla, no arranca la interfaz.
"""

from __future__ import annotations

import argparse
import logging
import sys

from .config import load_config
from .selfcheck import run_selfcheck


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):      # consola Windows (cp1252) o salida redirigida a fichero
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="python -m prototype", description="Asistente Paco · Aceros Paco S.L.")
    parser.add_argument("--selfcheck", action="store_true", help="solo ejecutar la autocomprobación y salir")
    parser.add_argument("--console", action="store_true", help="diálogo por teclado en la terminal (sin Qt ni audio)")
    parser.add_argument("--no-audio", action="store_true", help="interfaz sin micrófono ni altavoz")
    parser.add_argument("--headset", action="store_true", help="anti_echo_mode=headset_full_duplex (barge-in por voz)")
    parser.add_argument("--vad", choices=["silero", "energy"], help="forzar el motor VAD")
    parser.add_argument("--skip-selfcheck", action="store_true", help="arrancar sin autocomprobación (desarrollo)")
    parser.add_argument("--config", help="ruta alternativa a config.json")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("transitions").setLevel(logging.WARNING)
    logging.getLogger("faster_whisper").setLevel(logging.WARNING)
    if args.verbose:
        logging.getLogger("paco").setLevel(logging.DEBUG)
        logging.getLogger("paco.bus").setLevel(logging.INFO)
    cfg = load_config(args.config)
    if args.headset:
        cfg.set("audio.anti_echo_mode", "headset_full_duplex")
    if args.vad:
        cfg.set("vad.backend", args.vad)

    if not args.skip_selfcheck:
        ok = run_selfcheck(cfg)
        if args.selfcheck or not ok:
            return 0 if ok else 1

    if args.console:
        from .app import run_console

        return run_console(cfg)
    from .app import run_gui

    return run_gui(cfg, audio=not args.no_audio)


if __name__ == "__main__":
    sys.exit(main())
