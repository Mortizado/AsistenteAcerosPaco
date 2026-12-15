"""Regenera los planos SVG de despiece a partir del catálogo.

    python scripts/generate_blueprints.py
"""

from _common import ROOT

from prototype.blueprints import generate_all
from prototype.config import load_config
from prototype.speech.earcons import export_wavs

if __name__ == "__main__":
    cfg = load_config()
    for path in generate_all(cfg.path("paths.catalog"), cfg.path("paths.blueprints_dir")):
        print("SVG:", path.relative_to(ROOT))
    for path in export_wavs(ROOT / "prototype" / "assets" / "earcons"):
        print("WAV:", path.relative_to(ROOT))
