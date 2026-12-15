"""Validar el cómputo de medidas sin grabar audio de usuarios."""
import unittest
from unittest.mock import patch
import numpy as np

from principal.comparar_vad import evaluar, detectar


class TestComparacionVAD(unittest.TestCase):
    def test_silencio(self):
        fila = evaluar(np.zeros(16000, dtype=np.int16), "energia", "silencio")
        self.assertEqual(fila["falsos_positivos"], 0)
        self.assertIsNone(fila["retraso_fin_ms"])

    def test_dos_falsas_activaciones(self):
        pcm = np.repeat(np.array([0, 900, 0, 900, 0], dtype=np.int16), [512*30, 512*10, 512*30, 512*10, 512*30])
        fila = evaluar(pcm, "energia", "ruido")
        self.assertEqual(fila["falsos_positivos"], 2)
        self.assertEqual(fila["cierre_interno_ms"], 416)

    def test_con_referencia(self):
        pcm = np.repeat(np.array([0, 900, 0], dtype=np.int16), [512*20, 512*10, 512*20])
        fila = evaluar(pcm, "energia", "voz", 0.64, 0.96)
        self.assertEqual(fila["retraso_fin_ms"], 416)
        self.assertEqual(fila["omision"], 0)
        self.assertIsNone(evaluar(pcm, "energia", "voz")["retraso_fin_ms"])

    def test_cola_artificial_no_cuenta_para_retraso(self):
        pcm = np.repeat(np.array([0, 900], dtype=np.int16), [512*20, 512*10])
        fila = evaluar(pcm, "energia", "voz", 0.64, 0.96)
        self.assertEqual(fila["cierre_fuera_wav"], 1)
        self.assertIsNone(fila["retraso_fin_ms"])

    def test_omision_y_falso_positivo_fuera_de_la_frase(self):
        with patch("principal.comparar_vad.detectar", return_value=[(0.2, 0.4, 0.816)]):
            fila = evaluar(np.zeros(32000), "silero", "voz_ruido", 1, 1.3)
        self.assertEqual((fila["omision"], fila["falsos_positivos"]), (1, 1))
        self.assertIsNone(fila["retraso_fin_ms"])

    def test_anotacion_invalida(self):
        with self.assertRaises(ValueError):
            evaluar(np.zeros(16000), "energia", "voz", 0.8, 0.2)
