from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from principal.informe_hito2 import generar, vad, latencia


class TestInforme(unittest.TestCase):
    def test_sin_grabaciones(self):
        with TemporaryDirectory() as tmp:
            html = generar(Path(tmp))
        self.assertIn("Grabar la sesión VAD", html)
        self.assertIn("Evaluar las grabaciones", html)
        self.assertNotIn("<svg", html)

    def test_cero_no_es_ausencia(self):
        html = vad([dict(tipo="ruido", vad="silero", segundos="7", falsos_positivos="0")])
        self.assertIn("<td>7,0</td><td>0</td>", html)
        self.assertIn("Pendiente", html)

    def test_historico(self):
        h = latencia([dict(uso_ollama="False",habla_a_audio_ms="800")])
        self.assertIn("<td>800,0</td><td>1</td>", h)
        self.assertEqual(h.count("<svg"), 1)

    def test_parcial_y_transcripcion_vacia(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base/"corpus").mkdir()
            (base/"corpus/detalle.csv").write_text(
                "ambiente,palabras,errores,confianza,error_maquina,error_pieza,error_cantidad,persona,numero,referencia,reconocido\n"
                "ruido,2,2,,,,,P1,1,Hola Paco,\n",encoding="utf8")
            h = generar(base)
        self.assertIn("Resultados parciales", h)
        self.assertIn("100,0", h)
        self.assertIn("Sin texto", h)
