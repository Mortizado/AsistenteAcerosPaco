"""Pruebas sin micrófono ni descarga de modelos."""
import unittest
from unittest.mock import patch
import numpy as np

from principal import activacion_paco as a
from principal.wake_word import DetectorPaco, plantilla


class TestWakeWord(unittest.TestCase):
    def setUp(self):
        t = np.arange(12800) / 16000
        self.audio = np.sin(2 * np.pi * (300*t + 700*t*t)).astype(np.float32)
        self.ref = plantilla(self.audio)
        self.detector = DetectorPaco([("Hola Paco", self.ref)])

    def test_saludo_aislado(self):
        nombre, resto, coste = self.detector.detectar(self.audio)
        self.assertEqual(nombre, "Hola Paco")
        self.assertEqual(len(resto), 0)
        self.assertAlmostEqual(coste, 0, places=5)

    def test_rechaza_silencio_y_coincidencia_ambigua(self):
        self.assertIsNone(self.detector.detectar(np.zeros_like(self.audio)))
        ambiguo = DetectorPaco(self.detector.referencias, [self.ref])
        self.assertIsNone(ambiguo.detectar(self.audio))

    def test_espera_y_saludo_solo_no_transcriben(self):
        eventos = []

        def capturar(**opciones):
            if entrada.call_count == 2:
                opciones["tiempos"]["activacion"] = ("Hola Paco", len(self.audio), 0)
            return self.audio

        with patch.object(a, "cargar_detector", return_value=self.detector), \
             patch.object(a, "precargar_reconocedor"), \
             patch.object(a, "escuchar_frase", side_effect=capturar) as entrada, \
             patch.object(a, "transcribir_frase") as asr:
            a.escuchar_conversacion(eventos.append, cancelado=lambda: bool(eventos))
            asr.assert_not_called()
        self.assertEqual(eventos[0]["interpretation"]["evento"], "activacion")
