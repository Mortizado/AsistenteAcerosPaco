"""Pruebas de interrupción sin acceso a micrófono, altavoces ni servidor."""

import asyncio
import os
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from principal.emma import crear_emma, evento_voz
from principal.events import EventBus
from principal.interaction_manager import InteractionManager
from principal.modality_component import ModalityComponent
from principal.voz_qt import VozQt
from principal.voz_salida import hablar_por_frases


class TestInterrupcion(unittest.TestCase):
    def test_repite_solo_frases_completas(self):
        bus = EventBus()
        gestor = InteractionManager()
        gestor.conectar_bus(bus)
        canal = ModalityComponent("voz", bus)
        respuestas = []
        bus.suscribir("respuesta_voz", respuestas.append)
        canal.enviar_resultado(crear_emma("Piezas de la cizalla", "voz", 1))
        evento = evento_voz("interrupcion")
        evento["interpretation"]["frases_oidas"] = ["Primera frase."]
        canal.enviar_resultado(evento)
        canal.enviar_resultado(crear_emma("Repite", "voz", 1))
        self.assertEqual(respuestas[-1]["texto"], "Primera frase.")
        evento["interpretation"]["frases_oidas"] = []
        canal.enviar_resultado(evento)
        canal.enviar_resultado(crear_emma("Repite", "voz", 1))
        self.assertNotIn("Primera frase", respuestas[-1]["texto"])

    def test_corte_detiene_salida_y_no_sintetiza_tercera_frase(self):
        corte = Event()
        fragmento = SimpleNamespace(audio_float_array=np.ones(640, dtype=np.float32),
                                   sample_rate=16000, sample_channels=1)
        with patch("principal.voz_salida.precargar_voz") as cargar, patch("sounddevice.OutputStream") as salida:
            cargar.return_value.synthesize.return_value = [fragmento]
            altavoz = salida.return_value.__enter__.return_value
            def escribir(datos):
                if altavoz.write.call_count == 3:
                    corte.set()
            altavoz.write.side_effect = escribir
            oidas = hablar_por_frases("Una. Dos. Tres.", cancelado=corte.is_set)
            altavoz.abort.assert_called_once()
            self.assertEqual(oidas, ["Una."])
            self.assertEqual(cargar.return_value.synthesize.call_count, 2)

    def test_captura_la_orden_completa_una_sola_vez(self):
        voz = VozQt(None, "energia", auriculares=True)
        corte = Event()
        niveles = [0]*16 + [1200]*9 + [0]*13
        with patch("sounddevice.InputStream") as entrada:
            micro = entrada.return_value.__enter__.return_value
            micro.read.side_effect = [(np.full((512, 1), i, np.int16), False) for i in niveles]
            with voz._microfono_opcional(corte):
                self.assertTrue(corte.wait(2))
        audio, tiempos = voz._recoger_interrupcion()
        self.assertEqual(np.count_nonzero(audio), 9*512)
        self.assertLessEqual(tiempos["fin_habla"], tiempos["fin_captura"])
        self.assertIsNone(voz._recoger_interrupcion())

    def test_sin_auriculares_no_abre_otro_microfono(self):
        voz = VozQt(None, "silero")
        with patch("sounddevice.InputStream") as entrada:
            with voz._microfono_opcional(Event()):
                pass
            entrada.assert_not_called()

    def test_cancelar_antes_del_primer_token(self):
        # Simular una solicitud bloqueada sin conexión externa.
        with patch.dict(os.environ, {}, clear=True):
            from principal.interpretar_voz import _esperar_generacion
        corte, cerrado = Event(), Event()
        async def generar():
            try:
                corte.set()
                await asyncio.sleep(5)
            finally:
                cerrado.set()
        self.assertEqual(asyncio.run(_esperar_generacion(generar, corte.is_set, 1)), [])
        self.assertTrue(cerrado.is_set())

    def test_ollama_cierra_cliente_si_se_interrumpe_la_espera(self):
        with patch.dict(os.environ, {}, clear=True):
            from principal import interpretar_voz as llm
        from unittest.mock import AsyncMock
        corte = Event()

        async def esperar(**opciones):
            corte.set()
            await asyncio.sleep(5)

        with patch.object(llm, "AsyncClient") as cliente:
            cliente.return_value.chat = AsyncMock(side_effect=esperar)
            cliente.return_value.close = AsyncMock()
            resultado = llm.interpretar("consulta", {}, {"maquinas": []}, corte.is_set)
            cliente.return_value.close.assert_awaited_once()
            self.assertIsNone(resultado)

    def test_ollama_completa_consulta_normal(self):
        with patch.dict(os.environ, {}, clear=True):
            from principal import interpretar_voz as llm
        from unittest.mock import AsyncMock

        async def fragmentos():
            funcion = SimpleNamespace(name="consultar_piezas", arguments={"maquina": "Cizalla"})
            yield SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[SimpleNamespace(function=funcion)]))

        with patch.object(llm, "AsyncClient") as cliente:
            cliente.return_value.chat = AsyncMock(return_value=fragmentos())
            cliente.return_value.close = AsyncMock()
            resultado = llm.interpretar("consulta", {}, {"maquinas": [{"nombre": "Cizalla", "piezas": []}]}, lambda: False)
            self.assertIn("Cizalla", resultado)
            cliente.return_value.close.assert_awaited_once()
