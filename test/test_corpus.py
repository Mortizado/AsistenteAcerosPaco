from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import csv
import unittest

import numpy as np

from principal import corpus_voz as corpus
from principal.catalogo import list_machines


class TestCorpus(unittest.TestCase):
    def test_guion_equilibrado(self):
        filas = list(corpus.muestras(Path("base")))
        self.assertEqual(len(filas), 102)
        self.assertEqual(len({f[-1] for f in filas}), 102)
        self.assertEqual(len({f[3] for f in filas}), 51)
        for p in corpus.FRASES:
            self.assertEqual([f[3] for f in filas if f[:2] == (p, "silencio")],
                             [f[3] for f in filas if f[:2] == (p, "ruido")])

    def test_ediciones(self):
        self.assertEqual(corpus.errores(["a","b"], ["b"]), 1)
        self.assertEqual(corpus.errores(["a"], ["a","b"]), 1)
        self.assertEqual(corpus.errores(["a"], ["b"]), 1)
        self.assertEqual(corpus.errores(["a","b"], []), 2)

    def test_datos_importantes(self):
        f = corpus.puntuar("Dos válvulas para la plegadora", "2 filtros para la cizalla", list_machines())
        self.assertEqual(f["error_maquina"], 1)
        self.assertEqual(f["error_pieza"], 1)
        self.assertEqual(f["error_cantidad"], 0)
        self.assertEqual(f["errores"], 2)
        f = corpus.puntuar("Cuatro punzones", "3 punzones", list_machines())
        self.assertEqual(f["error_cantidad"], 1)
        self.assertIsNone(f["error_maquina"])

    def test_reanudar_sin_sobrescribir(self):
        with TemporaryDirectory() as tmp, patch("sounddevice.rec", return_value=np.ones((16000,1),np.int16)) as rec, patch("sounddevice.wait"):
            raiz = Path(tmp)
            with patch("builtins.input", side_effect=["", "", "s"]):
                corpus.grabar(raiz, "P1", "silencio")
            with patch("builtins.input", side_effect=["", "", "s"]):
                corpus.grabar(raiz, "P1", "silencio")
            self.assertEqual(rec.call_count, 2)
            self.assertEqual(len(list(raiz.rglob("*.wav"))), 2)

    def test_evaluar_sin_ejecutar_ordenes(self):
        with TemporaryDirectory() as tmp, patch("principal.reconocedor_voz.transcribir_frase"), patch.object(corpus, "leer", return_value=[]):
            raiz = Path(tmp)
            for p, c, n, texto, ruta in corpus.muestras(raiz):
                if p == "P1" and n == 11:
                    ruta.parent.mkdir(parents=True)
                    ruta.touch()
            with patch.object(corpus, "reconocer", side_effect=[(corpus.FRASES["P1"][10], .9), ("", None)]), patch("principal.interaction_manager.guardar_registro") as guardar:
                corpus.evaluar(raiz)
                guardar.assert_not_called()
            with (raiz / "resumen.csv").open(encoding="utf-8-sig") as archivo:
                filas = list(csv.DictReader(archivo))
            self.assertEqual([float(f["wer_porcentaje"]) for f in filas], [0, 100])
