"""Pruebas de captura sin abrir el micrófono ni descargar modelos."""

import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from principal import audio_capture as captura
from principal.escucha_automatica import escuchar_automaticamente


def bloque(valor):
    return np.full((captura.MUESTRAS_BLOQUE, 1), valor, dtype=np.int16)


class TestEscucha(unittest.TestCase):
    def setUp(self):
        stream = patch.object(captura.sd, "InputStream")
        self.entrada = stream.start()
        self.addCleanup(stream.stop)
        self.leer = self.entrada.return_value.__enter__.return_value.read

    def simular(self, niveles):
        self.leer.side_effect = [(bloque(nivel), False) for nivel in niveles]

    def test_pausa_corta_y_fin_por_silencio(self):
        pausa = [0] * (captura.BLOQUES_FIN - 1)
        niveles = [0] * 16 + [900] * 6 + pausa + [1200] * 6 + pausa + [0]
        self.simular(niveles)
        tiempos = {}
        audio = captura.escuchar_frase(vad="energia", tiempos=tiempos)
        self.assertIn("fin_habla", tiempos)
        np.testing.assert_array_equal(
            audio[::captura.MUESTRAS_BLOQUE] * 32768, niveles[8:]
        )

    def test_descarta_ruido_breve(self):
        self.simular([0]*16 + [800]*2 + [0]*25 + [1600]*6 + [0]*13)
        audio = captura.escuchar_frase(vad="energia")
        self.assertFalse(np.any(audio == 800 / 32768))
        self.assertEqual(audio.max(), 1600 / 32768)

    def test_cancelacion_durante_la_frase(self):
        self.simular([0]*16 + [900]*6)
        audio = captura.escuchar_frase(vad="energia", cancelado=lambda: self.leer.call_count >= 22)
        self.assertIsNone(audio)
        self.entrada.return_value.__exit__.assert_called_once()

    def test_silencio_no_sobrescribe_el_wav(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "anterior.wav"
            ruta.write_bytes(b"anterior")
            self.simular([0]*10)
            with patch.object(captura, "perf_counter", side_effect=range(20)):
                resultado = escuchar_automaticamente(vad="energia", ruta=ruta, segundos_espera=4)
            self.assertIsNone(resultado)
            self.assertEqual(ruta.read_bytes(), b"anterior")

    def test_wav_mono_16_khz_16_bits(self):
        self.simular([0]*16 + [-32768]*6 + [32767]*6 + [0]*13)
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "prueba.wav"
            self.assertEqual(escuchar_automaticamente(vad="energia", ruta=ruta), ruta)
            with wave.open(str(ruta), "rb") as archivo:
                self.assertEqual(archivo.getparams()[:3], (1, 2, 16000))
                pcm = np.frombuffer(archivo.readframes(archivo.getnframes()), dtype="<i2")
            self.assertEqual((pcm.min(), pcm.max()), (-32768, 32767))
