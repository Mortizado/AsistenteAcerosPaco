"""Ventana principal (PySide6). Solo vista: pinta lo que manda el IM y emite EMMA.

Accesibilidad (WCAG 2.2):
* navegación completa por teclado: Tab/Mayús+Tab, flechas en listas y plano,
  Enter para activar, Esc cancela, F2 habla; sin trampas de foco;
* contraste >= 4.5:1 (ver ``theme.py``), foco visible naranja de 3 px;
* controles >= 32 px (mínimo WCAG 24 px) que escalan con el zoom de interfaz;
* zoom de interfaz hasta 200 % (Ctrl+más / Ctrl+menos / Ctrl+0) con
  contenido en ``QScrollArea`` y recolocación en columna cuando no cabe;
* nombre y descripción accesibles en todos los widgets interactivos;
* estado siempre visible con color + símbolo + texto (no solo color ni sonido).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QBoxLayout, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QProgressBar, QPushButton, QScrollArea, QTabWidget,
                               QVBoxLayout, QWidget)

from .component import GUIModalityComponent
from .theme import STATE_STYLE, stylesheet
from .widgets import BlueprintView, SpectrogramWidget


def _a11y(widget, name: str, description: str):
    widget.setAccessibleName(name)
    widget.setAccessibleDescription(description)
    return widget


class MainWindow(QMainWindow):
    def __init__(self, gui: GUIModalityComponent, cfg):
        super().__init__()
        self.gui = gui
        self.cfg = cfg
        self.scales = list(cfg.get("gui.ui_scale_steps", [1.0, 1.25, 1.5, 1.75, 2.0]))
        self.scale_index = 0
        self.catalog: list[dict] = []
        self._speaking_turn: str | None = None
        self.setWindowTitle("Asistente Paco · Aceros Paco S.L.")
        self.resize(1280, 820)
        self._build()
        gui.bridge.event.connect(self.on_event, Qt.ConnectionType.QueuedConnection)
        self.apply_scale()
        self._set_state("inactivo")

    # ------------------------------------------------------------------
    # Construcción
    # ------------------------------------------------------------------
    def _button(self, text: str, name: str, desc: str, slot, kind: str = "") -> QPushButton:
        b = QPushButton(text)
        if kind:
            b.setObjectName(kind)
        b.clicked.connect(slot)
        b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return _a11y(b, name, desc)

    def _card(self) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("card")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        return frame, lay

    def _label(self, text: str = "", obj: str = "", wrap: bool = True) -> QLabel:
        lab = QLabel(text)
        lab.setWordWrap(wrap)
        lab.setTextFormat(Qt.TextFormat.PlainText)
        lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if obj:
            lab.setObjectName(obj)
        return lab

    def _build(self) -> None:
        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        self.banner = _a11y(self._label("", wrap=True), "Estado del asistente",
                            "Muestra si Paco está en espera, escuchando, pensando, pidiendo confirmación o con error.")
        self.banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.banner.setMinimumHeight(56)
        top = QHBoxLayout()                          # barra superior: estado + pantalla completa
        top.addWidget(self.banner, 1)
        self.btn_fullscreen = self._button(self.FS_ENTER, "Pantalla completa",
                                           "Alterna entre pantalla completa y ventana normal (F11).",
                                           self.toggle_fullscreen)
        top.addWidget(self.btn_fullscreen, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(top)
        self.sub_status = _a11y(self._label("Iniciando…", "muted"), "Estado del micrófono", "Estado del audio y avisos.")
        outer.addWidget(self.sub_status)

        self.body = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.body.setSpacing(12)
        outer.addLayout(self.body, 1)

        # ---- columna conversación -----------------------------------------
        left, ll = self._card()
        ll.addWidget(self._label("Has dicho", "heading"))
        self.transcript = _a11y(self._label("—"), "Lo que ha entendido Paco", "Última frase reconocida o escrita.")
        ll.addWidget(self.transcript)
        self.conf_bar = _a11y(QProgressBar(), "Confianza del reconocimiento",
                              "Porcentaje de confianza de la última frase reconocida por voz.")
        self.conf_bar.setRange(0, 100)
        self.conf_bar.setFormat("Confianza %p %")
        ll.addWidget(self.conf_bar)
        ll.addWidget(self._label("Paco", "heading"))
        self.response = _a11y(self._label("Di «Paco» y tu pregunta, o escríbela abajo.", "response"),
                              "Respuesta de Paco", "Texto de la última respuesta, también leído en voz alta.")
        ll.addWidget(self.response)

        # panel de bienvenida («Hola Paco») y de guía paso a paso para registrar
        self.guide_box = QFrame()
        self.guide_box.setObjectName("card")
        gb = QVBoxLayout(self.guide_box)
        self.guide_title = self._label("", "heading")
        self.guide_text = _a11y(self._label(""), "Ayuda de Paco",
                                "Bienvenida con las máquinas y funciones, o los pasos para registrar.")
        gb.addWidget(self.guide_title)
        gb.addWidget(self.guide_text)
        self.guide_box.hide()
        ll.addWidget(self.guide_box)

        self.confirm_box = QFrame()
        self.confirm_box.setObjectName("card")
        cb = QVBoxLayout(self.confirm_box)
        self.confirm_text = _a11y(self._label(""), "Acción pendiente de confirmación", "Qué hará Paco si confirmas.")
        cb.addWidget(self.confirm_text)
        row = QHBoxLayout()
        self.btn_yes = self._button("&Sí, confirmar", "Confirmar acción", "Ejecuta la acción pendiente (Alt+S).",
                                    lambda: self.gui.send_intent("responder_confirmacion", {"respuesta": "si"}, "Sí"),
                                    "ok")
        self.btn_no = self._button("&No, cancelar", "Rechazar acción", "Descarta la acción pendiente (Alt+N).",
                                   lambda: self.gui.send_intent("responder_confirmacion", {"respuesta": "no"}, "No"),
                                   "danger")
        row.addWidget(self.btn_yes)
        row.addWidget(self.btn_no)
        cb.addLayout(row)
        self.confirm_box.hide()
        ll.addWidget(self.confirm_box)

        row = QHBoxLayout()
        self.input = _a11y(QLineEdit(), "Escribir pregunta",
                           "Escribe una pregunta u orden para Paco y pulsa Enter.")
        self.input.setPlaceholderText("Escribe aquí, p. ej. «¿qué par lleva el rodamiento de la cizalla?»")
        self.input.returnPressed.connect(self._send_text)
        row.addWidget(self.input, 1)
        row.addWidget(self._button("Enviar", "Enviar pregunta", "Envía el texto escrito a Paco.", self._send_text))
        ll.addLayout(row)

        row = QHBoxLayout()
        self.btn_talk = self._button("🎤 Hablar (F2)", "Hablar", "Activa la escucha sin decir «Paco» (F2).",
                                     self.gui.push_to_talk)
        self.btn_cancel = self._button("✋ Parar / cancelar (Esc)", "Parar o cancelar",
                                       "Interrumpe la respuesta hablada y cancela la acción en curso (Esc).",
                                       self.gui.cancel, "danger")
        row.addWidget(self.btn_talk)
        row.addWidget(self.btn_cancel)
        ll.addLayout(row)

        self.spectrogram = SpectrogramWidget(int(self.cfg.get("audio.spectrogram.n_mels", 40)),
                                             int(self.cfg.get("audio.spectrogram.n_mfcc", 13)))
        ll.addWidget(self.spectrogram, 1)

        row = QHBoxLayout()
        row.addWidget(self._label("Detector de voz:", "muted", wrap=False))
        self.vad_selector = _a11y(QComboBox(), "Detector de actividad de voz",
                                  "Elige el detector de voz: neuronal (Silero), recomendado con ruido de taller, "
                                  "o por energía, para ambientes silenciosos. El cambio es inmediato.")
        self.vad_selector.addItem("VAD neuronal (Silero) · con ruido", "silero")
        self.vad_selector.addItem("VAD por energía · poco ruido", "energy")
        self.vad_selector.setCurrentIndex(max(0, self.vad_selector.findData(self.cfg.get("vad.backend", "silero"))))
        self.vad_selector.currentIndexChanged.connect(
            lambda _i: self.gui.set_vad(self.vad_selector.currentData()))
        row.addWidget(self.vad_selector, 1)
        ll.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(self._label("Tamaño de interfaz:", "muted", wrap=False))
        row.addWidget(self._button("A−", "Reducir tamaño de interfaz", "Reduce el zoom de la interfaz (Ctrl+menos).",
                                   lambda: self.change_scale(-1)))
        row.addWidget(self._button("A+", "Aumentar tamaño de interfaz", "Aumenta el zoom de la interfaz hasta 200 % (Ctrl+más).",
                                   lambda: self.change_scale(+1)))
        self.scale_label = self._label("100 %", "muted", wrap=False)
        row.addWidget(self.scale_label)
        row.addStretch(1)
        ll.addLayout(row)
        self.body.addWidget(left, 1)

        # ---- columna contenido ----------------------------------------------
        self.tabs = _a11y(QTabWidget(), "Vistas del taller",
                          "Pestañas: máquinas, despiece, ficha de pieza y registros. Ctrl+Tab para cambiar.")
        # Sin flechas de desplazamiento (miden < 24 px): las 4 pestañas siempre visibles enteras.
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        # máquinas
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.addWidget(self._label("Máquinas (Enter: ver despiece)", "heading"))
        self.machines = _a11y(QListWidget(), "Lista de máquinas", "Flechas para elegir, Enter para ver su despiece.")
        self.machines.itemActivated.connect(self._machine_activated)
        self.machines.currentRowChanged.connect(self._fill_parts)
        pl.addWidget(self.machines)
        pl.addWidget(self._label("Piezas (Enter: ver ficha)", "heading"))
        self.parts = _a11y(QListWidget(), "Lista de piezas", "Flechas para elegir, Enter para ver la ficha técnica.")
        self.parts.itemActivated.connect(self._part_activated)
        pl.addWidget(self.parts, 1)
        self.tabs.addTab(page, "Máquinas")
        # despiece
        page = QWidget()
        pl = QVBoxLayout(page)
        self.bp_info = _a11y(self._label("Sin plano abierto. Di «enséñame el despiece de la cizalla».", "heading"),
                             "Información del plano", "Máquina, hoja y zoom del plano visible.")
        pl.addWidget(self.bp_info)
        self.blueprint = BlueprintView()
        self.blueprint.navigate.connect(self._navigate)
        pl.addWidget(self.blueprint, 1)
        row = QHBoxLayout()
        for text, name, accion in (("◀ Hoja", "Hoja anterior", "pagina_anterior"),
                                   ("Hoja ▶", "Hoja siguiente", "siguiente_pagina"),
                                   ("Zoom −", "Alejar", "zoom_out"), ("Zoom +", "Acercar", "zoom_in"),
                                   ("Vista completa", "Restablecer zoom", "reset_zoom")):
            row.addWidget(self._button(text, name, f"{name} en el plano de despiece.",
                                       lambda _=False, a=accion: self._navigate(a, "")))
        pl.addLayout(row)
        self.tabs.addTab(page, "Despiece")
        # ficha
        page = QWidget()
        pl = QVBoxLayout(page)
        self.part_detail = _a11y(self._label("Elige una pieza o pregunta por ella."), "Ficha técnica",
                                 "Referencia, par de apriete, stock y procedimiento de la pieza activa.")
        self.part_detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        pl.addWidget(self.part_detail, 1)
        self.tabs.addTab(page, "Pieza")
        # registros
        page = QWidget()
        pl = QVBoxLayout(page)
        self.records = _a11y(QListWidget(), "Registros de la sesión", "Incidencias y partes guardados tras confirmar.")
        pl.addWidget(self.records, 1)
        self.tabs.addTab(page, "Registros")
        self.body.addWidget(self.tabs, 1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(root)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll = scroll
        self.setCentralWidget(scroll)

        for seq, slot in (("F2", self.gui.push_to_talk), ("Esc", self.gui.cancel), ("F11", self.toggle_fullscreen),
                          ("Ctrl++", lambda: self.change_scale(+1)), ("Ctrl+=", lambda: self.change_scale(+1)),
                          ("Ctrl+-", lambda: self.change_scale(-1)), ("Ctrl+0", lambda: self.change_scale(-99))):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(slot)

    # ------------------------------------------------------------------
    # Escalado / disposición
    # ------------------------------------------------------------------
    @property
    def scale(self) -> float:
        return self.scales[self.scale_index]

    def change_scale(self, delta: int) -> None:
        self.scale_index = max(0, min(len(self.scales) - 1, self.scale_index + delta))
        self.apply_scale()

    FS_ENTER = "⛶  Pantalla completa (F11)"
    FS_EXIT = "🗗  Salir de pantalla completa (F11)"

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()
        self._sync_fullscreen_button()

    def _sync_fullscreen_button(self) -> None:
        full = self.isFullScreen()
        self.btn_fullscreen.setText(self.FS_EXIT if full else self.FS_ENTER)
        self.btn_fullscreen.setAccessibleName("Salir de pantalla completa" if full else "Pantalla completa")
        self.btn_fullscreen.setAccessibleDescription(
            "Vuelve a la ventana normal (F11)." if full else "Ocupa toda la pantalla (F11).")

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "btn_fullscreen"):
            self._sync_fullscreen_button()

    def apply_scale(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(self.scale, int(self.cfg.get("gui.base_font_pt", 12)),
                                         int(self.cfg.get("gui.min_control_px", 32))))
        self.scale_label.setText(f"{int(self.scale * 100)} %")
        self.btn_fullscreen.setMinimumHeight(round(36 * self.scale))   # ≥ 36 px: cómodo con guantes
        self._relayout()

    def _relayout(self) -> None:
        narrow = self.width() < 900 * self.scale ** 0.7
        self.body.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    # ------------------------------------------------------------------
    # Acciones de usuario → EMMA
    # ------------------------------------------------------------------
    def _send_text(self) -> None:
        text = self.input.text()
        if text.strip():
            self.transcript.setText(f"⌨ {text}")
            self.conf_bar.setValue(100)
            self.gui.send_text(text)
            self.input.clear()

    def _machine_activated(self, item: QListWidgetItem) -> None:
        self.gui.send_intent("mostrar_despiece", {"maquina": item.data(Qt.ItemDataRole.UserRole)},
                             f"Despiece {item.text()}")

    def _fill_parts(self, row: int) -> None:
        self.parts.clear()
        if 0 <= row < len(self.catalog):
            m = self.catalog[row]
            for p in m["piezas"]:
                it = QListWidgetItem(f'{p["nombre"]} · {p["referencia"]} · stock {p["stock"]} '
                                     f'· hoja {p["pagina"]}, n.º {p["numero"]}')
                it.setData(Qt.ItemDataRole.UserRole, (m["maquina"], p["nombre"]))
                self.parts.addItem(it)

    def _part_activated(self, item: QListWidgetItem) -> None:
        maquina, pieza = item.data(Qt.ItemDataRole.UserRole)
        self.gui.send_intent("consultar_dato_tecnico", {"maquina": maquina, "pieza": pieza, "dato": "todo"},
                             f"Ficha {pieza}")

    def _navigate(self, accion: str, direccion: str) -> None:
        args = {"accion": accion}
        if direccion:
            args["direccion"] = direccion
        self.gui.send_intent("navegar_vista", args, accion)

    # ------------------------------------------------------------------
    # Eventos del IM → vista
    # ------------------------------------------------------------------
    def _set_state(self, state: str, extra: str = "") -> None:
        bg, fg, icon, label = STATE_STYLE.get(state, STATE_STYLE["error"])
        self.banner.setText(f"{icon}  {label}{extra}")
        self.banner.setStyleSheet(f"background:{bg}; color:{fg}; font-weight:800; border-radius:8px; padding:8px;"
                                  f"font-size:{round(int(self.cfg.get('gui.base_font_pt', 12)) * 1.8 * self.scale, 1)}pt;")
        self.banner.setAccessibleDescription(f"Estado: {label}")
        self._state = state

    def _flash(self, text: str, bg: str) -> None:
        self.banner.setText(text)
        self.banner.setStyleSheet(self.banner.styleSheet().split("background:")[0] +
                                  f"background:{bg}; color:#FFFFFF; font-weight:800; border-radius:8px; padding:8px;"
                                  f"font-size:{round(int(self.cfg.get('gui.base_font_pt', 12)) * 1.8 * self.scale, 1)}pt;")
        QTimer.singleShot(900, lambda: self._set_state(self._state))

    def on_event(self, event: dict) -> None:
        if event["mmi"] == "StartRequest":
            self.catalog = event.get("data", {}).get("catalogo", [])
            self.machines.clear()
            for m in self.catalog:
                it = QListWidgetItem(f'{m["maquina"]} · {m.get("modelo", "")}')
                it.setData(Qt.ItemDataRole.UserRole, m["maquina"])
                self.machines.addItem(it)
            if self.catalog:
                self.machines.setCurrentRow(0)
            return
        if event["mmi"] != "ExtensionNotification":
            return
        d = event.get("data", {})
        name = d.get("name")
        if name == "status":
            pending = d.get("pending")
            self._set_state(d.get("state", "error"),
                            f" · intento {d.get('nomatch')}" if d.get("nomatch") else "")
            if not pending:
                self.confirm_box.hide()
            if d.get("state") == "procesando":     # nueva petición: la ayuda anterior ya no aplica
                self.guide_box.hide()
        elif name == "audio_frame":
            self.spectrogram.push(d)
        elif name == "transcript":
            self.transcript.setText(f"🎤 {d.get('text', '')}")
            self.conf_bar.setValue(int(round(100 * float(d.get("confidence", 0)))))
        elif name == "speech_status":
            self.sub_status.setText(d.get("text", ""))
        elif name == "speak":
            if d.get("turn_id") != self._speaking_turn:
                self._speaking_turn = d.get("turn_id")
                self.response.setText(d.get("text", ""))
            else:
                self.response.setText(self.response.text() + " " + d.get("text", ""))
        elif name == "earcon":
            if d.get("earcon") == "confirmado":
                self._flash("✓  HECHO", "#146C2E")
            elif d.get("earcon") == "error":
                self._flash("✗  NO ENTENDIDO / ERROR", "#B3261E")
        elif name == "render":
            self._render(d)

    def _render(self, d: dict) -> None:
        view = d.get("view")
        if view == "respuesta":
            self.response.setText(d.get("text", ""))
        elif view == "despiece":
            bp = d["blueprint"]
            self.blueprint.show_blueprint(bp["ruta"], float(d.get("zoom", 1.0)), d.get("pan", [0, 0]), d.get("highlight"))
            hl = f" · resaltada n.º {d['highlight']}" if d.get("highlight") else ""
            self.bp_info.setText(f'{bp["maquina"]} · hoja {bp["pagina"]}/{bp["total_paginas"]} — {bp["titulo"]} · '
                                 f'zoom {int(float(d.get("zoom", 1)) * 100)} %{hl}')
            self.tabs.setCurrentIndex(1)
        elif view == "maquina":
            nombre = d["resumen"]["maquina"]
            for row in range(self.machines.count()):
                if self.machines.item(row).data(Qt.ItemDataRole.UserRole) == nombre:
                    self.machines.setCurrentRow(row)          # rellena la lista de piezas
            self.tabs.setCurrentIndex(0)
        elif view == "pieza":
            x = d["detalle"]
            self.part_detail.setText(
                f'{x["pieza"]} — {x["maquina"]}\n\nReferencia: {x["referencia"]}\nPar de apriete: {x["par_apriete_nm"]} Nm\n'
                f'Stock en almacén: {x["stock"]} uds.\nPlano: hoja {x["plano"]["pagina"]}, n.º {x["plano"]["numero"]}\n\n'
                f'Procedimiento:\n{x["procedimiento"]}')
            self.tabs.setCurrentIndex(2)
        elif view == "registros":
            u = d.get("ultimo", {})
            detail = (f'Incidencia n.º {u.get("id")} · {u.get("maquina")} · {u.get("pieza")}: {u.get("descripcion")} '
                      f'({u.get("gravedad")})' if u.get("tipo") == "incidencia" else
                      f'Parte n.º {u.get("id")} · {u.get("maquina")} · {u.get("accion_realizada")} · '
                      f'{u.get("duracion_minutos")} min')
            self.records.insertItem(0, "✓ " + detail)
            self.tabs.setCurrentIndex(3)
        elif view == "bienvenida":
            self.guide_title.setText("Hola. Máquinas: " + ", ".join(d.get("maquinas", [])))
            self.guide_text.setText("\n".join(f"{i}. {t}: {x}" for i, (t, x) in enumerate(d.get("funciones", []), 1))
                                    + "\n\nInterrúmpeme cuando quieras: Esc, F2 o (con auriculares) hablando.")
            self.guide_box.show()
        elif view == "guia":
            self.guide_title.setText(d.get("titulo", ""))
            self.guide_text.setText("\n".join(f"{i}. {p}" for i, p in enumerate(d.get("pasos", []), 1))
                                    + f'\n\nEjemplo: «{d.get("ejemplo", "")}»')
            self.guide_box.show()
        elif view == "confirmacion":
            tag = "ACCIÓN IRREVERSIBLE · " if d.get("irreversible") else ""
            campos = "".join(f"\n  {k}: {v}" for k, v in d.get("campos", []))
            self.confirm_text.setText(tag + d.get("text", "") + campos)
            self.confirm_box.show()
            self.btn_yes.setFocus(Qt.FocusReason.OtherFocusReason)
        elif view == "confirmacion_cerrada":
            self.confirm_box.hide()
        elif view == "nomatch":
            self.transcript.setText(f'{self.transcript.text()}  · no entendido ({d.get("intento")}/{d.get("maximo")})')
            if d.get("ayuda"):
                self.sub_status.setText("ℹ " + d["ayuda"])
        elif view == "ignorado":
            self.sub_status.setText(f'Ignorado (no has dicho «Paco»): «{d.get("text", "")}»')
        elif view in ("error", "aviso"):
            self.sub_status.setText(("⚠ " if view == "error" else "") + d.get("text", ""))
