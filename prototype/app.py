"""Ensamblado de componentes: bus, DataComponent, IM, voz y GUI."""

from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass

from .blueprints import generate_all
from .config import Config
from .data_component import DataComponent
from .interaction_manager import InteractionManager
from .llm import create_backend
from .mmi.bus import EventBus
from .telemetry import LatencyTracker

log = logging.getLogger("paco.app")


@dataclass
class Core:
    cfg: Config
    bus: EventBus
    data: DataComponent
    tracker: LatencyTracker
    im: InteractionManager


def build_core(cfg: Config, backend=None, *, latency_log: bool = True) -> Core:
    bus = EventBus()
    data = DataComponent(cfg.path("paths.catalog"), cfg.path("paths.database"), cfg.path("paths.blueprints_dir"))
    missing = [p for m in data.machines for p in m["paginas"] if not (data.blueprints_dir / p["archivo"]).is_file()]
    if missing:
        generate_all(data.catalog_path, data.blueprints_dir)
    tracker = LatencyTracker(cfg.path("paths.latency_log") if latency_log else None)
    prompt = cfg.path("paths.system_prompt").read_text(encoding="utf-8")
    im = InteractionManager(cfg, bus, data, backend or create_backend(cfg), tracker, system_prompt=prompt)
    return Core(cfg, bus, data, tracker, im)


def run_gui(cfg: Config, *, audio: bool = True) -> int:
    from PySide6.QtWidgets import QApplication

    from .gui.component import GUIModalityComponent
    from .gui.main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    core = build_core(cfg)
    core.im.start()
    gui = GUIModalityComponent(core.bus)
    window = MainWindow(gui, cfg)
    speech = None
    if audio:
        from .speech.component import SpeechModalityComponent

        speech = SpeechModalityComponent(core.bus, cfg, vocabulary=core.data.vocabulary(), tracker=core.tracker,
                                         forms=core.data.spoken_forms())
    else:
        from .speech.component import SpeechModalityComponent

        # sin micrófono ni altavoz: el componente sigue cerrando turnos (texto en pantalla)
        speech = SpeechModalityComponent(core.bus, cfg, vocabulary=core.data.vocabulary(), tracker=core.tracker,
                                         forms=core.data.spoken_forms(), enable_input=False, enable_output=False)
        window.sub_status.setText("Audio desactivado (--no-audio): usa el teclado.")
    gui.start()
    speech.start()
    if not core.im.backend.ping():
        window.sub_status.setText(f"⚠ El LLM ({core.im.backend.name}) no responde o falta el modelo. "
                                  "Arranca Ollama: «ollama serve» y «ollama pull " + str(cfg.get("llm.ollama.model")) + "».")
    else:
        threading.Thread(target=warm_llm, args=(core,), daemon=True).start()
    window.show()
    if app.platformName() in ("offscreen", "minimal"):
        log.warning("Qt usa la plataforma '%s': la ventana NO será visible (quita QT_QPA_PLATFORM)",
                    app.platformName())
    log.info("Interfaz lista (plataforma %s) · LLM %s · VAD %s · eco %s", app.platformName(), core.im.backend.name, cfg.get("vad.backend"),
             cfg.get("audio.anti_echo_mode"))
    code = app.exec()
    log.info("Cerrando: %d bloques de audio analizados", getattr(speech, "blocks_processed", 0))
    speech.shutdown()
    core.im.stop()
    return code


def warm_llm(core: Core) -> float | None:
    """Precalienta el LLM con el prompt REAL y las herramientas.

    Así Ollama carga el modelo y deja en caché KV el prefijo (prompt de sistema +
    esquemas), que es lo caro: en frío ~20 s, en caliente < 1 s de prompt.
    """
    import time

    from .interaction_manager import Turn
    from .llm import CancelToken

    try:
        t0 = time.perf_counter()
        msgs = core.im._build_messages(Turn("warmup", "hola", 1.0, "keyboard"))
        core.im.backend.chat_stream(msgs, core.im.tools.schemas(), lambda _t: None, CancelToken())
        return time.perf_counter() - t0
    except Exception as exc:
        log.info("Precalentamiento del LLM fallido: %s", exc)
        return None


def run_console(cfg: Config) -> int:
    """Diálogo por teclado en terminal (sin Qt ni audio), con el mismo IM y LLM."""
    from .mmi.emma import make_emma
    from .mmi.modality import ModalityComponent

    core = build_core(cfg)
    done = threading.Event()

    class Console(ModalityComponent):
        def on_extension(self, event):
            d = event["data"]
            if d.get("name") == "speak":
                print(f"  Paco: {d['text']}")
            elif d.get("name") == "speak_end":
                self.send_extension("output_done", turn_id=d["turn_id"], spoken=[],
                                    expect_reply=d.get("expect_reply", False))
                done.set()
            elif d.get("name") == "status":
                print(f"  [{d['state']}]")

    console = Console("console", core.bus)
    core.im.start()
    console.request_context()
    print("Asistente Paco (consola). Escribe tu pregunta; 'salir' para terminar.")
    while True:
        try:
            text = input("Tú: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text.lower() in ("salir", "exit", "quit"):
            break
        if not text:
            continue
        done.clear()
        console.send_done(make_emma(modality="keyboard", confidence=1.0, tokens=text))
        done.wait(timeout=float(cfg.get("llm.total_timeout_s", 30)) + 5)
    core.im.stop()
    return 0
