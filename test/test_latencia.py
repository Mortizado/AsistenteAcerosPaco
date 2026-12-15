"""Comprobaciones de latencia sin servidor de modelos ni dispositivos de audio."""
import asyncio
import os
import unittest
from unittest.mock import patch

from principal.voz_qt import VozQt


class TestLatencia(unittest.TestCase):
    def test_distingue_sintesis_de_espera(self):
        tiempos = dict(fin_habla=1, fin_captura=1.5, fin_transcripcion=2,
                       inicio_ollama=2.1, fin_ollama=10.1, timeout_ollama=10.1,
                       inicio_piper=10.2, primer_fragmento_piper=10.4, primer_audio=10.5)
        fila = VozQt(None, "silero")._fila_latencia(tiempos)
        self.assertEqual(fila["estado_ollama"], "timeout")
        self.assertIsNone(fila["primer_fragmento_ollama_ms"])
        self.assertEqual(fila["ollama_total_ms"], 8000)
        self.assertEqual(fila["piper_sintesis_ms"], 200)
        self.assertEqual(fila["habla_a_audio_ms"], 9500)

    def test_consulta_directa(self):
        fila = VozQt(None, "energia")._fila_latencia(dict(fin_habla=1, primer_audio=1.8))
        self.assertEqual(fila["estado_ollama"], "no_usado")
        self.assertIsNone(fila["ollama_total_ms"])
        self.assertEqual(fila["habla_a_audio_ms"], 800)

    def test_limite_inicial_solo_antes_del_primer_fragmento(self):
        with patch.dict(os.environ, {}, clear=True):
            from principal.interpretar_voz import _esperar_generacion

        async def generar():
            await asyncio.sleep(0.06)
            return ["resultado"]

        def simular(recibido):
            return asyncio.run(_esperar_generacion(
                generar, lambda: False, limite=1, recibido=lambda: recibido, espera_inicial=0,
            ))

        with self.assertRaises(TimeoutError):
            simular(False)
        self.assertEqual(simular(True), ["resultado"])
