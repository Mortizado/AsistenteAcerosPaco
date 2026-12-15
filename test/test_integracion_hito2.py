"""Pruebas de integración del Hito 2, con datos de ensayo en directorio temporal."""
import tempfile
import unittest
from pathlib import Path
import numpy as np

from principal.calibracion import comparar, calcular, umbrales
from principal.corpus_voz import escribir, muestras
from principal.emma import crear_emma
from principal.events import EventBus
from principal.interaction_manager import InteractionManager
from principal.modality_component import ModalityComponent
from principal.rasgos_audio import analizar


def ensayo():
    return [dict(persona=p, ambiente=c, numero=n, referencia=frase,
                 reconocido=frase if n % 2 else "otro texto",
                 confianza=0.92 if n % 2 else 0.42)
            for p,c,n,frase,_ in muestras(Path("."))]


class TestCalibracion(unittest.TestCase):
    def test_reserva_no_decide_limites(self):
        datos = ensayo()
        primera = comparar(datos)
        for fila in datos:
            if fila["numero"] in (5,10,15):
                fila.update(reconocido="distinto", confianza=0.99)
        segunda = comparar(datos)
        self.assertEqual(primera[:2], segunda[:2])
        self.assertEqual([f["n"] for f in segunda], [84,84,18,18])
        self.assertGreaterEqual(segunda[1]["cmax"], 0.8)

    def test_incompletos_y_duplicados(self):
        with self.assertRaises(ValueError):
            comparar(ensayo()[:-1])
        datos = ensayo()
        datos[-1] = datos[0]
        with self.assertRaises(ValueError):
            comparar(datos)

    def test_no_aplica_sin_solicitud(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / "corpus").mkdir()
            escribir(raiz / "corpus/detalle.csv", ensayo())
            ruta = raiz / "umbrales.json"
            resultado = calcular(raiz)
            self.assertFalse(ruta.exists())
            calcular(raiz, aplicar=True)
            self.assertEqual(umbrales(ruta), (resultado[1]["cmin"],resultado[1]["cmax"]))

    def test_senal(self):
        rms, mfcc, espectro, motor = analizar(np.sin(np.arange(16000)*.15))
        self.assertEqual(mfcc.shape, (13, len(rms)))
        self.assertEqual(espectro.shape[1], len(rms))
        self.assertTrue(np.isfinite(mfcc).all())
        self.assertGreater(rms.max(), 0)


class TestIntegracion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = Path(tmp.name) / "datos.db"
        bus = EventBus()
        self.gestor = InteractionManager(ruta_registros=self.ruta)
        self.gestor.conectar_bus(bus)
        self.voz = ModalityComponent("voz", bus)
        self.respuestas, self.vistas, self.pasos = [], [], []
        bus.suscribir("respuesta_voz", self.respuestas.append)
        bus.suscribir("resultado_consulta", self.vistas.append)
        bus.suscribir("navegacion_voz", self.pasos.append)

    def decir(self, texto, propuesta=None):
        dato = crear_emma(texto, "voz", 1)
        dato["turno"] = len(self.respuestas) + 1
        if propuesta:
            dato["interpretation"]["propuesta"] = propuesta
        self.voz.enviar_resultado(dato)
        self.assertEqual(self.respuestas[-1]["turno"], dato["turno"])

    def test_ordenes_de_pantalla(self):
        self.decir("Enséñame el despiece de la cizalla")
        self.assertEqual(self.vistas[-1]["tarea"], "mostrar_despiece")
        for frase in ("Amplía el plano", "Reduce la imagen", "Siguiente página", "Página anterior"):
            self.decir(frase)
        self.assertEqual([x["accion"] for x in self.pasos], ["ampliar","reducir","siguiente","anterior"])
        self.decir("Qué referencia tiene la matriz")
        self.assertEqual(self.vistas[-1]["machine"]["nombre"], "Plegadora")
        self.assertEqual(self.vistas[-1]["pieza"], "Matriz")

    def test_modelo_no_confirma(self):
        self.decir("Hay una avería", "Registra una incidencia en la cizalla por cuchilla desgastada")
        self.assertEqual(self.gestor.state, "confirmando")
        self.assertFalse(self.ruta.exists())
        self.decir("Cancela la operación")
        self.decir("Confirmo")
        self.assertFalse(self.ruta.exists())

    def test_no_registrar(self):
        self.decir("No guardes el parte", "Registra el parte: revisión del filtro")
        self.assertIsNone(self.gestor.consulta_voz_pendiente)
        self.assertFalse(self.ruta.exists())

    def test_dictado_y_cancelacion(self):
        self.decir("Anota en el parte tres correas para la cizalla")
        self.assertIn("tres correas", self.respuestas[-1]["texto"])
        self.decir("No lo guardes")
        self.assertEqual(self.gestor.state, "inactivo")
        self.assertFalse(self.ruta.exists())
