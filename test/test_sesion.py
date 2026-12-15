"""Ciclo de conversación sin micrófono, red ni escritura en el catálogo."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from principal.emma import crear_emma, evento_voz
from principal.events import EventBus
from principal.interaction_manager import InteractionManager
from principal.modality_component import ModalityComponent


class TestSesion(unittest.TestCase):
    def setUp(self):
        carpeta = TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "prueba.sqlite3"
        bus = EventBus()
        self.gestor = InteractionManager(ruta_registros=self.ruta)
        self.gestor.conectar_bus(bus)
        self.voz = ModalityComponent("voz", bus)
        self.salidas = []
        bus.suscribir("respuesta_voz", self.salidas.append)

    def decir(self, texto):
        self.voz.enviar_resultado(crear_emma(texto, "voz", 1.0))

    def preparar(self):
        self.decir("Qué piezas tiene la cizalla")
        self.decir("Registra una incidencia: el rodamiento de la cizalla está dañado")
        self.assertEqual(self.gestor.state, "confirmando")

    def verificar_cierre(self):
        self.assertEqual(self.gestor.state, "inactivo")
        self.assertIsNone(self.gestor.contexto_voz.confirmados["maquina"])
        self.assertIsNone(self.gestor.consulta_voz_pendiente)
        self.decir("confirmo")
        self.assertFalse(self.ruta.exists())

    def test_despedida(self):
        self.preparar()
        self.voz.enviar_resultado(evento_voz("despedida", crear_emma("Adiós Paco", "voz", 1)))
        self.assertFalse(self.salidas[-1]["seguir"])
        self.verificar_cierre()

    def test_dos_ausencias(self):
        self.preparar()
        self.voz.enviar_resultado(evento_voz("silencio"))
        self.assertTrue(self.salidas[-1]["seguir"])
        self.assertEqual(self.gestor.state, "confirmando")
        self.voz.enviar_resultado(evento_voz("sin_reconocimiento"))
        self.assertFalse(self.salidas[-1]["seguir"])
        self.verificar_cierre()

    def test_reinicia_contador(self):
        self.voz.enviar_resultado(evento_voz("silencio"))
        self.decir("Qué piezas tiene la cizalla")
        self.voz.enviar_resultado(evento_voz("silencio"))
        self.assertTrue(self.salidas[-1]["seguir"])

    def test_fin_audio_sin_respuesta_extra(self):
        self.preparar()
        n = len(self.salidas)
        self.voz.enviar_resultado(evento_voz("fin_audio"))
        self.assertEqual(len(self.salidas), n)
        self.verificar_cierre()

    def test_interrupcion_conserva_maquina_pero_no_guardado(self):
        self.preparar()
        self.voz.enviar_resultado(evento_voz("interrupcion"))
        self.assertEqual(self.gestor.contexto_voz.confirmados["maquina"], "Cizalla")
        self.assertIsNone(self.gestor.consulta_voz_pendiente)
        self.decir("confirmo")
        self.assertFalse(self.ruta.exists())

    def test_captura_consola_y_reactivacion(self):
        from principal import activacion_paco as a

        frases = iter(["Ruido", "Hola Paco, qué piezas tiene la cizalla", "Gracias Paco",
                       "Confirmo", "Hola Paco", None, None, "Adiós"])
        salidas, esperas = [], []

        def capturar(segundos_espera, **opciones):
            esperas.append(segundos_espera)
            frase = next(frases)
            if opciones["detector"] and frase and frase.startswith("Hola Paco"):
                opciones["tiempos"]["activacion"] = ("Hola Paco", len("Hola Paco, "), 0.1)
            return frase

        with patch.object(a, "cargar_detector"), patch.object(a, "precargar_reconocedor"), patch.object(a, "escuchar_frase", capturar), \
             patch.object(a, "transcribir_frase", lambda t: crear_emma(t, "voz", 1)):
            a.escuchar_conversacion(a.crear_consola(salidas.append), cancelado=lambda: len(esperas) >= 8)
        self.assertEqual(esperas, [None, None, 8, None, None, 8, 8, None])
        self.assertEqual(len(salidas), 5)
        self.assertIn("Rodamiento", salidas[0])
