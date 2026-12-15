"""Paleta de alto contraste (WCAG 2.2) y hoja de estilos escalable.

Todas las parejas texto/fondo se comprueban en la autocomprobación con la
fórmula de luminancia relativa de WCAG (mínimo 4.5:1 para texto normal).
"""

from __future__ import annotations

PALETTE = {
    "bg": "#F2F4F7",
    "surface": "#FFFFFF",
    "text": "#14202B",
    "muted": "#3D4B59",
    "border": "#5B6875",
    "primary": "#0B57D0",
    "on_primary": "#FFFFFF",
    "focus": "#E8710A",
    "danger": "#B3261E",
    "ok": "#146C2E",
}

# Estado → (fondo, texto, símbolo, rótulo)
STATE_STYLE = {
    "inactivo":    ("#5F6B76", "#FFFFFF", "⏸", "EN ESPERA · di «Paco» o pulsa Hablar"),
    "escuchando":  ("#0B57D0", "#FFFFFF", "🎤", "ESCUCHANDO"),
    "procesando":  ("#8A5300", "#FFFFFF", "…", "PENSANDO"),
    "confirmando": ("#6A1B9A", "#FFFFFF", "?", "¿CONFIRMAS? · Sí (Enter) / No (Esc)"),
    "ejecutando":  ("#146C2E", "#FFFFFF", "⚙", "EJECUTANDO"),
    "error":       ("#B3261E", "#FFFFFF", "✗", "ERROR"),
}

CONTRAST_PAIRS = [
    ("text", "bg"), ("text", "surface"), ("muted", "surface"), ("muted", "bg"),
    ("on_primary", "primary"), ("on_primary", "danger"), ("on_primary", "ok"),
]


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(fg: str, bg: str) -> float:
    a, b = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def all_contrasts() -> dict[str, float]:
    out = {f"{f}/{b}": contrast(PALETTE[f], PALETTE[b]) for f, b in CONTRAST_PAIRS}
    for state, (bg, fg, _, _) in STATE_STYLE.items():
        out[f"estado:{state}"] = contrast(fg, bg)
    return out


def stylesheet(scale: float, base_pt: int, min_px: int) -> str:
    p = PALETTE
    pt = round(base_pt * scale, 1)
    big = round(base_pt * 1.6 * scale, 1)
    ctrl = int(min_px * scale)
    return f"""
    QWidget {{ background: {p['bg']}; color: {p['text']}; font-size: {pt}pt; }}
    QFrame#card, QListWidget, QLineEdit, QTextBrowser, QGraphicsView, QTabWidget::pane {{
        background: {p['surface']}; border: 2px solid {p['border']}; border-radius: 6px; }}
    QLabel {{ background: transparent; }}
    QLabel#muted {{ color: {p['muted']}; }}
    QLabel#response {{ font-size: {big}pt; font-weight: 600; }}
    QLabel#heading {{ font-weight: 700; }}
    QPushButton {{ background: {p['primary']}; color: {p['on_primary']}; border: 2px solid {p['primary']};
        border-radius: 6px; padding: {int(6 * scale)}px {int(14 * scale)}px; min-height: {ctrl}px; min-width: {ctrl}px;
        font-weight: 600; }}
    QPushButton#danger {{ background: {p['danger']}; border-color: {p['danger']}; }}
    QPushButton#ok {{ background: {p['ok']}; border-color: {p['ok']}; }}
    QPushButton:disabled {{ background: #6B7480; border-color: #6B7480; color: #FFFFFF; }}
    QPushButton:focus, QLineEdit:focus, QListWidget:focus, QGraphicsView:focus, QTabBar::tab:focus {{
        outline: none; border: {max(3, int(3 * scale))}px solid {p['focus']}; }}
    QLineEdit {{ min-height: {ctrl}px; padding: 2px 8px; }}
    QComboBox {{ min-height: {ctrl}px; padding: 2px 8px; background: {p['surface']}; color: {p['text']};
        border: 2px solid {p['border']}; border-radius: 6px; }}
    QComboBox:focus {{ border: {max(3, int(3 * scale))}px solid {p['focus']}; }}
    QComboBox QAbstractItemView {{ background: {p['surface']}; color: {p['text']};
        selection-background-color: {p['primary']}; selection-color: {p['on_primary']}; }}
    QListWidget::item {{ min-height: {ctrl}px; padding: 2px 6px; }}
    QListWidget::item:selected {{ background: {p['primary']}; color: {p['on_primary']}; }}
    QTabBar::tab {{ min-height: {ctrl}px; min-width: {int(ctrl * 2.5)}px; padding: 4px 12px;
        background: {p['surface']}; border: 2px solid {p['border']}; }}
    QTabBar::tab:selected {{ background: {p['primary']}; color: {p['on_primary']}; }}
    QProgressBar {{ border: 2px solid {p['border']}; border-radius: 4px; min-height: {int(18 * scale)}px;
        background: {p['surface']}; color: {p['text']}; text-align: center; }}
    QProgressBar::chunk {{ background: {p['primary']}; }}
    QScrollArea {{ border: none; }}
    """
