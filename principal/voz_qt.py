"""Componente Qt que mantiene la captura y la síntesis fuera de la interfaz."""

from collections import deque
import csv
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from queue import Empty, Queue
from threading import Event
from time import perf_counter
import winsound

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from .audio_capture import escuchar_frase
from .emma import evento_voz


class VozQt(QThread):
    interpretacion = Signal(dict)
    mensaje = Signal(str)
    error = Signal(str)
    espectrograma = Signal(QImage)

    def __init__(self, parent, vad, auriculares=False):
        super().__init__(parent)
        self.respuestas = Queue()
        self.vad = vad
        self.auriculares = auriculares
        self.historial_audible = deque(maxlen=10)
        self._pendiente = None
        self._turno = 0

    def run(self):
        try:
            from sounddevice import PortAudioError

            from .activacion_paco import escuchar_conversacion
            from .voz_salida import hablar_por_frases, precargar_voz
            # Las consultas locales siguen disponibles aunque falte el cliente del modelo.
            try:
                from .interpretar_voz import interpretar
            except ImportError as exc:
                print("Ollama no disponible:", exc)
                interpretar = None

            def reproducir(texto, tono="escuchando", tiempos=None):
                if self.isInterruptionRequested():
                    return
                if tono:
                    self._tono(tono)
                inicio = perf_counter()
                if tiempos is not None:
                    tiempos["inicio_piper"] = inicio
                self.mensaje.emit(texto)
                cancelacion = Event()
                def cancelado():
                    return self.isInterruptionRequested() or cancelacion.is_set()

                def primer_audio():
                    if tiempos is not None:
                        tiempos["primer_audio"] = perf_counter()
                    print(f"Primer audio desde inicio de Piper: {(perf_counter() - inicio) * 1000:.1f} ms")

                def sintetizado():
                    if tiempos is not None:
                        tiempos["primer_fragmento_piper"] = perf_counter()

                try:
                    with self._microfono_opcional(cancelacion):
                        oidas = hablar_por_frases(
                            texto, cancelado=cancelado, primer_audio=primer_audio,
                            sintetizado=sintetizado,
                        )
                except (OSError, PortAudioError) as error:
                    self._tono("error")
                    self.error.emit(f"No pude reproducir la respuesta: {error}. Paco: {texto}")
                    return
                if tiempos is not None:
                    self._guardar_latencia(tiempos)
                self.historial_audible.extend(oidas)
                if cancelacion.is_set():
                    evento = evento_voz("interrupcion")
                    evento["interpretation"]["frases_oidas"] = oidas
                    self.interpretacion.emit(evento)
                    self.mensaje.emit("Respuesta interrumpida. Te escucho.")

            def consultar(emma):
                self._turno += 1
                emma = {**emma, "turno": self._turno}
                entrada = emma["interpretation"]
                if not entrada.get("evento") or entrada["text"]:
                    self._tono("procesando")
                tiempos = emma["tiempos"]
                entrada["puede_interpretar"] = True
                self.interpretacion.emit(emma)
                limite = perf_counter() + 4
                while not self.isInterruptionRequested():
                    try:
                        respuesta = self.respuestas.get(timeout=0.1)
                    except Empty:
                        if perf_counter() >= limite:
                            self.interpretacion.emit(evento_voz("interrupcion"))
                            reproducir("No pude completar esa consulta. ¿La repetimos?", "error", tiempos)
                            return
                        continue
                    if respuesta.get("turno") != self._turno:
                        continue  # Una respuesta vencida no pertenece a esta consulta.
                    if respuesta.get("interpretar"):
                        self.mensaje.emit("Estoy interpretando tu consulta con Ollama…")
                        tiempos["inicio_ollama"] = perf_counter()
                        cancelacion = Event()
                        if interpretar is None:
                            tiempos["error_ollama"] = perf_counter()
                            propuesta = None
                        else:
                            with self._microfono_opcional(cancelacion):
                                propuesta = interpretar(
                                    entrada["text"], respuesta["contexto"], respuesta["catalogo"],
                                    lambda: self.isInterruptionRequested() or cancelacion.is_set(),
                                    marcar=lambda hito: tiempos.setdefault(hito, perf_counter()),
                                )
                        tiempos["fin_ollama"] = perf_counter()
                        if propuesta:
                            tiempos["propuesta_ollama"] = tiempos["fin_ollama"]
                        if cancelacion.is_set():
                            self.interpretacion.emit(evento_voz("interrupcion"))
                            self.mensaje.emit("Consulta interrumpida. Te escucho.")
                            return True
                        if self.isInterruptionRequested():
                            return
                        nueva = {
                            **entrada, "evento": "consulta", "puede_interpretar": False, "propuesta": propuesta,
                        }
                        self.interpretacion.emit({**emma, "interpretation": nueva})
                        limite = perf_counter() + 4
                        continue
                    reproducir(respuesta["texto"], respuesta.get("tono"),
                               tiempos if "fin_habla" in tiempos else None)
                    if not respuesta["seguir"]:
                        self.historial_audible.clear()
                    return respuesta["seguir"]

            self.mensaje.emit("Preparando la voz de Paco…")
            try:
                precargar_voz()
            except Exception as error:
                print(f"No se pudo precargar la voz: {error}")
            if self.isInterruptionRequested():
                return

            escuchar_conversacion(
                consultar,
                cancelado=self.isInterruptionRequested,
                vad=self.vad,
                audio_recibido=self._analizar_audio,
                recoger_interrupcion=self._recoger_interrupcion,
                estado=self.mensaje.emit,
            )
        except Exception as error:
            self._tono("error")
            self.error.emit(f"No se pudo usar el audio: {error}")

    @staticmethod
    def _tono(estado):
        tonos = {"escuchando": 620, "procesando": 460, "error": 245, "confirmado": 820}
        try:
            winsound.Beep(tonos[estado], 65)
        except RuntimeError:
            pass

    def _analizar_audio(self, audio):
        import numpy as np

        from .rasgos_audio import analizar
        rms, mfcc, espectro, motor = analizar(audio)
        energia = float(np.mean(rms))
        print(f"Rasgos con {motor}: {mfcc.shape[0]} MFCC, {len(rms)} ventanas.")
        imagen = np.ascontiguousarray(
            (np.flipud(espectro)[::3] + 80).clip(0, 80) * (255 / 80), dtype=np.uint8
        )
        alto, ancho = imagen.shape
        self.espectrograma.emit(QImage(
            imagen.data, ancho, alto, imagen.strides[0], QImage.Format.Format_Grayscale8
        ).copy())
        print(f"Energía RMS media: {energia:.4f}")

    def _recoger_interrupcion(self):
        pendiente, self._pendiente = self._pendiente, None
        return pendiente

    @contextmanager
    def _microfono_opcional(self, cancelacion):
        """Una sola captura detecta el corte y conserva la orden desde el inicio."""
        if not self.auriculares:
            yield
            return

        fin = Event()
        tiempos = {}

        def capturar():
            audio = escuchar_frase(
                vad=self.vad, tiempos=tiempos, al_detectar=cancelacion.set,
                cancelado=lambda: self.isInterruptionRequested() or (
                    fin.is_set() and not cancelacion.is_set()
                ),
            )
            tiempos["fin_captura"] = perf_counter()
            return audio

        # Si hubo voz, dejar que el VAD complete la frase antes de reabrir el micro.
        with ThreadPoolExecutor(max_workers=1) as hilo:
            captura = hilo.submit(capturar)
            try:
                yield
            finally:
                fin.set()
                audio = captura.result()
                if cancelacion.is_set() and audio is not None and not self.isInterruptionRequested():
                    self._pendiente = (audio, tiempos)

    def _fila_latencia(self, tiempos):
        from .reconocedor_voz import ANCHO_BUSQUEDA

        etapas = {
            "vad_fin_ms": ("fin_habla", "fin_captura"),
            "whisper_ms": ("fin_captura", "fin_transcripcion"),
            "primer_fragmento_ollama_ms": ("inicio_ollama", "primer_fragmento_ollama"),
            "ollama_total_ms": ("inicio_ollama", "fin_ollama"),
            "piper_sintesis_ms": ("inicio_piper", "primer_fragmento_piper"),
            "transcripcion_a_piper_ms": ("fin_transcripcion", "primer_fragmento_piper"),
            "piper_a_audio_ms": ("primer_fragmento_piper", "primer_audio"),
            "habla_a_audio_ms": ("fin_habla", "primer_audio"),
        }
        fila = {"vad": self.vad, "uso_ollama": "inicio_ollama" in tiempos}
        fila["beam_size"] = ANCHO_BUSQUEDA
        fila["estado_ollama"] = "sin_propuesta" if fila["uso_ollama"] else "no_usado"
        for marca in ("timeout", "error", "propuesta"):
            if marca + "_ollama" in tiempos:
                fila["estado_ollama"] = marca
                break
        for nombre, (inicio, fin) in etapas.items():
            fila[nombre] = round((tiempos[fin] - tiempos[inicio]) * 1000, 1) if inicio in tiempos and fin in tiempos else None
        return fila

    def _guardar_latencia(self, tiempos):
        if "primer_audio" not in tiempos or "fin_habla" not in tiempos:
            return
        fila = self._fila_latencia(tiempos)
        ruta = Path(__file__).resolve().parents[1] / "data" / "latencia_voz_v2.csv"
        try:
            with ruta.open("a", encoding="utf-8", newline="") as archivo:
                escritor = csv.DictWriter(archivo, fieldnames=list(fila))
                if archivo.tell() == 0:
                    escritor.writeheader()
                escritor.writerow(fila)
        except OSError as error:
            print(f"No se pudo guardar la medición de latencia: {error}")
