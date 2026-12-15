"""Generación de planos de despiece SVG a partir del catálogo.

Cada página dibuja un esquema técnico simplificado de la máquina con globos
numerados (el número coincide con ``pieza.plano.numero``) y una tabla de
leyenda con referencia y par de apriete. Se generan una vez y se versionan en
``prototype/assets/blueprints``; ``python -m scripts.generate_blueprints`` los
regenera si cambia el catálogo.
"""

from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

W, H = 1200, 800
INK = "#1b2733"
LINE = "#33506b"
FILL = "#e8eef4"
ACCENT = "#b3261e"

# Formas esquemáticas por máquina/página: lista de primitivas y la posición
# (x, y) del elemento que señala cada globo numerado.
SHAPES: dict[tuple[str, int], tuple[list[str], dict[int, tuple[int, int]]]] = {
    ("cizalla", 1): ([
        '<rect x="120" y="420" width="600" height="80" rx="6"/>',            # mesa
        '<rect x="140" y="250" width="560" height="60" rx="6"/>',            # viga
        '<polygon points="160,310 680,310 660,345 180,345"/>',               # cuchilla
        '<rect x="200" y="360" width="40" height="50"/><rect x="400" y="360" width="40" height="50"/><rect x="600" y="360" width="40" height="50"/>',
        '<rect x="90" y="300" width="30" height="200"/>',                     # guía lateral
        '<rect x="120" y="500" width="40" height="160"/><rect x="680" y="500" width="40" height="160"/>',
    ], {1: (420, 328), 2: (420, 385), 3: (105, 400)}),
    ("cizalla", 2): ([
        '<circle cx="250" cy="300" r="90"/><circle cx="250" cy="300" r="35"/>',  # polea
        '<circle cx="250" cy="560" r="45"/>',                                     # motor
        '<path d="M160 300 L205 560 M340 300 L295 560" fill="none" stroke-width="10"/>',  # correa
        '<rect x="420" y="270" width="80" height="60"/><circle cx="460" cy="300" r="22"/>',  # rodamiento
        '<rect x="340" y="290" width="460" height="20"/>',                         # eje
        '<rect x="600" y="430" width="200" height="40"/><rect x="780" y="380" width="30" height="140"/>',  # tope
        '<rect x="830" y="420" width="40" height="60" rx="8"/>',                    # sensor
    ], {1: (460, 300), 2: (700, 450), 3: (183, 430), 4: (250, 220), 5: (850, 450)}),
    ("plegadora", 1): ([
        '<rect x="150" y="160" width="560" height="70" rx="6"/>',            # trancha
        '<polygon points="380,230 480,230 430,330"/>',                       # punzón
        '<polygon points="330,420 530,420 530,480 330,480 330,420 400,420 430,380 460,420"/>',  # matriz
        '<rect x="150" y="480" width="560" height="70" rx="6"/>',            # bancada
        '<rect x="740" y="160" width="24" height="390"/>',                    # regla
        '<rect x="380" y="640" width="100" height="40" rx="10"/>',           # pedal
    ], {1: (430, 290), 2: (470, 455), 3: (752, 350), 4: (430, 660)}),
    ("plegadora", 2): ([
        '<rect x="180" y="150" width="120" height="330" rx="10"/><rect x="215" y="480" width="50" height="120"/>',  # cilindro
        '<rect x="420" y="250" width="120" height="70" rx="4"/><rect x="455" y="320" width="50" height="40"/>',     # válvula
        '<rect x="620" y="420" width="160" height="110" rx="12"/><circle cx="700" cy="475" r="32"/>',              # bomba
        '<rect x="840" y="420" width="70" height="140" rx="14"/>',                                                  # filtro
        '<path d="M300 300 H420 M540 285 H620 V420 M780 470 H840" fill="none" stroke-width="8"/>',
    ], {1: (240, 320), 2: (480, 285), 3: (700, 475), 4: (875, 490)}),
    ("soldadura", 1): ([
        '<rect x="140" y="300" width="300" height="300" rx="10"/><rect x="170" y="330" width="120" height="70"/>',   # equipo
        '<rect x="320" y="440" width="90" height="90" rx="6"/><circle cx="365" cy="485" r="26"/>',                  # rodillo
        '<path d="M440 360 C 560 300, 640 420, 760 330" fill="none" stroke-width="12"/>',                           # manguera
        '<polygon points="760,310 880,270 890,300 770,345"/>',                                                       # antorcha
        '<rect x="890" y="270" width="45" height="34" rx="6"/>',                                                    # boquilla
        '<rect x="935" y="280" width="30" height="12"/>',                                                           # tubo contacto
        '<rect x="520" y="420" width="70" height="200" rx="30"/><rect x="535" y="380" width="40" height="40"/>',   # botella + manorreductor
        '<path d="M300 600 C 330 680, 420 700, 470 660" fill="none" stroke-width="8"/><rect x="460" y="640" width="60" height="30" rx="6"/>',  # masa
    ], {1: (820, 305), 2: (912, 287), 3: (950, 286), 4: (365, 485), 5: (555, 400), 6: (490, 655)}),
}


def _balloon(n: int, x: int, y: int, bx: int, by: int) -> str:
    return (f'<line x1="{x}" y1="{y}" x2="{bx}" y2="{by}" stroke="{ACCENT}" stroke-width="2"/>'
            f'<circle cx="{x}" cy="{y}" r="5" fill="{ACCENT}"/>'
            f'<circle cx="{bx}" cy="{by}" r="22" fill="#ffffff" stroke="{ACCENT}" stroke-width="3"/>'
            f'<text x="{bx}" y="{by + 8}" text-anchor="middle" font-size="24" font-weight="700" fill="{ACCENT}">{n}</text>')


def render_page(machine: dict, page: dict) -> str:
    key = (machine["id"], page["pagina"])
    shapes, anchors = SHAPES.get(key, ([], {}))
    parts = sorted((p for p in machine["piezas"] if p["plano"]["pagina"] == page["pagina"]),
                   key=lambda p: p["plano"]["numero"])
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           f'font-family="DejaVu Sans, Segoe UI, Arial, sans-serif" role="img" '
           f'aria-label="Despiece {escape(machine["nombre"])}, página {page["pagina"]}">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<rect x="10" y="10" width="{W - 20}" height="{H - 20}" fill="none" stroke="{INK}" stroke-width="3"/>']
    # rejilla técnica tenue
    out.append('<g stroke="#d5dde5" stroke-width="1">' +
               "".join(f'<line x1="{x}" y1="20" x2="{x}" y2="{H - 20}"/>' for x in range(60, W - 20, 60)) +
               "".join(f'<line x1="20" y1="{y}" x2="{W - 20}" y2="{y}"/>' for y in range(60, H - 20, 60)) + "</g>")
    out.append(f'<g fill="{FILL}" stroke="{LINE}" stroke-width="4" stroke-linejoin="round">{"".join(shapes)}</g>')
    # globos: colocados por encima del dibujo, desplazados en abanico
    for i, part in enumerate(parts):
        n = part["plano"]["numero"]
        x, y = anchors.get(n, (200 + 100 * i, 400))
        bx = min(max(x + (70 if i % 2 == 0 else -70), 60), 980)
        by = max(y - 90 - 20 * (i % 3), 60)
        out.append(_balloon(n, x, y, bx, by))
    # cajetín y leyenda
    tx, ty = 20, H - 120
    out.append(f'<rect x="{tx}" y="{ty}" width="{W - 40}" height="100" fill="#f7f9fb" stroke="{INK}" stroke-width="2"/>')
    out.append(f'<text x="{tx + 16}" y="{ty + 38}" font-size="28" font-weight="700" fill="{INK}">'
               f'{escape(machine["nombre"])} · {escape(machine.get("modelo", ""))}</text>')
    out.append(f'<text x="{tx + 16}" y="{ty + 74}" font-size="20" fill="{INK}">Hoja {page["pagina"]}/'
               f'{len(machine["paginas"])} — {escape(page["titulo"])} · Aceros Paco S.L. · datos simulados</text>')
    lx, ly = 980, 40
    out.append(f'<rect x="{lx - 10}" y="{ly - 10}" width="210" height="{36 * len(parts) + 46}" fill="#ffffff" stroke="{INK}" stroke-width="2"/>')
    out.append(f'<text x="{lx}" y="{ly + 16}" font-size="18" font-weight="700" fill="{INK}">N.º  Pieza</text>')
    for i, part in enumerate(parts):
        yy = ly + 50 + 36 * i
        out.append(f'<text x="{lx}" y="{yy}" font-size="17" fill="{INK}"><tspan font-weight="700" fill="{ACCENT}">'
                   f'{part["plano"]["numero"]}</tspan>  {escape(part["nombre"])}</text>')
        out.append(f'<text x="{lx + 26}" y="{yy + 16}" font-size="12" fill="#3d4b59">'
                   f'{escape(part["referencia"])} · {part["par_apriete_nm"]} Nm</text>')
    out.append("</svg>")
    return "\n".join(out)


def generate_all(catalog_path: Path, out_dir: Path) -> list[Path]:
    catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for machine in catalog["maquinas"]:
        for page in machine["paginas"]:
            target = out_dir / page["archivo"]
            target.write_text(render_page(machine, page), encoding="utf-8")
            written.append(target)
    return written
