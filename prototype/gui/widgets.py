"""Widgets de solo-visualización: espectrograma en tiempo real y visor de planos."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from PySide6.QtCore import QByteArray, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QGraphicsSvgItem
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView, QSizePolicy, QWidget


def _colormap() -> np.ndarray:
    """Mapa perceptual azul-oscuro → amarillo (similar a 'magma', sin matplotlib)."""
    stops = np.array([[0, 0, 16], [40, 11, 84], [122, 26, 109], [200, 60, 80], [248, 140, 50], [252, 230, 120]], float)
    xs = np.linspace(0, 1, len(stops))
    t = np.linspace(0, 1, 256)
    lut = np.stack([np.interp(t, xs, stops[:, c]) for c in range(3)], axis=1).astype(np.uint8)
    return lut


class SpectrogramWidget(QWidget):
    """Espectrograma mel desplazable + tira MFCC + medidor de energía."""

    def __init__(self, n_mels: int = 40, n_mfcc: int = 13, columns: int = 220, parent=None):
        super().__init__(parent)
        self.n_mels, self.n_mfcc, self.columns = n_mels, n_mfcc, columns
        self.mel = np.full((n_mels, columns), -90.0, np.float32)
        self.mfcc = np.zeros((n_mfcc, columns), np.float32)
        self.rms = 0.0
        self.muted = False
        self.lut = _colormap()
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Espectrograma del micrófono")
        self.setAccessibleDescription("Representación visual en tiempo real del sonido captado: "
                                      "frecuencias en vertical, tiempo en horizontal.")

    def push(self, frame: dict) -> None:
        mel = np.asarray(frame.get("mel_db", []), np.float32)
        if len(mel) != self.n_mels:
            return
        self.mel = np.roll(self.mel, -1, axis=1)
        self.mel[:, -1] = mel
        mf = np.asarray(frame.get("mfcc", []), np.float32)
        if len(mf) == self.n_mfcc:
            self.mfcc = np.roll(self.mfcc, -1, axis=1)
            self.mfcc[:, -1] = mf
        self.rms = float(frame.get("rms", 0.0))
        self.muted = bool(frame.get("muted", False))
        self.update()

    def _image(self, data: np.ndarray, lo: float, hi: float) -> QImage:
        norm = np.clip((data - lo) / (hi - lo), 0, 1)
        idx = (np.flipud(norm) * 255).astype(np.uint8)
        rgb = np.ascontiguousarray(self.lut[idx])
        h, w, _ = rgb.shape
        return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        r = self.rect()
        meter_w = max(14, r.width() // 40)
        spec_h = int(r.height() * 0.72)
        p.drawImage(QRectF(0, 0, r.width() - meter_w - 4, spec_h), self._image(self.mel, -80, 0))
        mf = self.mfcc[1:]
        lim = max(1.0, float(np.percentile(np.abs(mf), 98)))
        p.drawImage(QRectF(0, spec_h + 3, r.width() - meter_w - 4, r.height() - spec_h - 3), self._image(mf, -lim, lim))
        level = min(1.0, max(0.0, (20 * np.log10(self.rms + 1e-9) + 70) / 60))
        p.fillRect(r.width() - meter_w, 0, meter_w, r.height(), QColor("#1B2733"))
        color = QColor("#6B7480") if self.muted else QColor("#2E9E4F")
        p.fillRect(r.width() - meter_w, int(r.height() * (1 - level)), meter_w, int(r.height() * level) + 1, color)
        p.setPen(QPen(QColor("#FFFFFF")))
        p.drawText(6, 16, "MIC SILENCIADO (Paco habla)" if self.muted else "mel")
        p.drawText(6, spec_h + 16, "MFCC")
        p.end()


class BlueprintView(QGraphicsView):
    """Visor SVG. Zoom, desplazamiento y resaltado los decide el IM;
    las teclas solo emiten peticiones (``navigate``) hacia el IM."""

    navigate = Signal(str, str)  # accion, direccion

    # Globo numerado: círculo blanco con borde y número rojos. Al resaltar se invierte
    # (relleno rojo, número blanco; contraste 6,5:1) para que se vea sin depender del color.
    BALLOON_TEMPLATE = r'(<circle cx="\d+" cy="\d+" r=")22(" fill=")#ffffff("[^>]*/><text[^>]*fill=")#b3261e(">{n}</text>)'
    HIGHLIGHT = "#b3261e"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item: QGraphicsSvgItem | None = None
        self.renderer: QSvgRenderer | None = None
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setAccessibleName("Plano de despiece")
        self.setAccessibleDescription("Plano técnico con piezas numeradas; la pieza seleccionada se marca en rojo. "
                                      "Más y menos o rueda: zoom. 0: vista completa. Flechas: desplazar "
                                      "(sin zoom, → y ← cambian de hoja). Av Pág y Re Pág: cambiar de hoja.")
        self._zoom, self._pan = 1.0, (0, 0)
        self.setMinimumSize(240, 200)

    def show_blueprint(self, path: str, zoom: float, pan: list[int], highlight: int | None) -> None:
        try:
            svg = Path(path).read_text(encoding="utf-8")
        except OSError:
            return
        if highlight is not None:  # resaltar EN ROJO el globo de la pieza seleccionada
            pattern = self.BALLOON_TEMPLATE.replace("{n}", str(int(highlight)))
            svg = re.sub(pattern, lambda m: (m.group(1) + "30" + m.group(2) + self.HIGHLIGHT + m.group(3)
                                             + "#ffffff" + m.group(4)), svg)
        self.renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        self.scene().clear()
        self.item = QGraphicsSvgItem()
        self.item.setSharedRenderer(self.renderer)
        self.scene().addItem(self.item)
        self.scene().setSceneRect(self.item.boundingRect())
        self._zoom, self._pan = zoom, tuple(pan)
        self._apply()

    def _apply(self) -> None:
        if self.item is None:
            return
        self.resetTransform()
        self.fitInView(self.item, Qt.AspectRatioMode.KeepAspectRatio)
        self.scale(self._zoom, self._zoom)
        center = self.item.boundingRect().center()
        self.centerOn(center.x() + self._pan[0], center.y() + self._pan[1])

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mapping = {Qt.Key.Key_Left: ("desplazar", "izquierda"), Qt.Key.Key_Right: ("desplazar", "derecha"),
                   Qt.Key.Key_Up: ("desplazar", "arriba"), Qt.Key.Key_Down: ("desplazar", "abajo"),
                   Qt.Key.Key_Plus: ("zoom_in", ""), Qt.Key.Key_Equal: ("zoom_in", ""),
                   Qt.Key.Key_Minus: ("zoom_out", ""), Qt.Key.Key_0: ("reset_zoom", ""),
                   Qt.Key.Key_PageDown: ("siguiente_pagina", ""), Qt.Key.Key_PageUp: ("pagina_anterior", "")}
        if self._zoom <= 1.0 and key in (Qt.Key.Key_Right, Qt.Key.Key_Left):
            # Con la hoja entera a la vista no hay nada que desplazar: → / ← pasan de hoja.
            mapping[Qt.Key.Key_Right] = ("siguiente_pagina", "")
            mapping[Qt.Key.Key_Left] = ("pagina_anterior", "")
        if key in mapping:
            self.navigate.emit(*mapping[key])
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event) -> None:
        self.navigate.emit("zoom_in" if event.angleDelta().y() > 0 else "zoom_out", "")
