from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from principal.emma import crear_emma
from principal.events import EventBus
from principal.interaction_manager import InteractionManager
from principal.modality_component import ModalityComponent


class TestDialogoVoz(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = Path(temporal.name) / "registros.sqlite3"
        self.bus = EventBus()
        self.gestor = InteractionManager(ruta_registros=self.ruta)
        self.gestor.conectar_bus(self.bus)
        self.voz = ModalityComponent("voz", self.bus)
        self.respuestas = []
        self.resultados = []
        self.bus.suscribir("respuesta_voz", lambda datos: self.respuestas.append(datos["texto"]))
        self.bus.suscribir("resultado_consulta", self.resultados.append)

    def decir(self, texto, confianza=1.0):
        self.voz.enviar_resultado(crear_emma(texto, "voz", confianza))

    def test_confirma_consulta_y_recuerda_maquina(self):
        self.voz.solicitar_contexto()
        self.decir("¿Qué piezas tiene la cizalla?", 0.70)
        self.assertEqual(self.gestor.state, "confirmando")
        self.assertEqual(self.resultados, [])
        self.decir("confirmo")
        self.assertEqual(self.resultados[-1]["machine"]["nombre"], "Cizalla")
        self.assertIn("Rodamiento", self.respuestas[-1])
        self.decir("¿Qué par de apriete tiene el rodamiento?")
        self.assertIn("45 newton metro", self.respuestas[-1])
        self.assertEqual(self.gestor.contexto_voz.confirmados["pieza"], "Rodamiento")

    def test_cuchillas_no_heredan_par_del_rodamiento(self):
        for frase in ("Par de aprietes de las cuchillas", "¿Y las cuchillas?", "¿Y la cuchilla?"):
            with self.subTest(frase=frase):
                self.decir("Par de apriete del rodamiento de la cizalla")
                self.assertIn("45 newton metro", self.respuestas[-1])
                self.decir(frase)
                self.assertIn("30 newton metro", self.respuestas[-1])
                self.assertNotIn("45", self.respuestas[-1])
                self.decir("¿Y su referencia?")
                self.assertIn("CUC-001", self.respuestas[-1])
                self.decir("¿Cuántos repuestos quedan?")
                self.assertIn("2 unidades", self.respuestas[-1])

    def test_aclara_pieza_desconocida_o_ambigua(self):
        self.decir("Par de apriete del rodamiento de la cizalla")
        for frase in ("Par de apriete del motor", "Par del rodamiento y las cuchillas"):
            self.decir(frase)
            self.assertIn("¿De qué pieza", self.respuestas[-1])
            self.assertNotIn("45", self.respuestas[-1])
            self.decir("Las cuchillas")
            self.assertIn("30 newton metro", self.respuestas[-1])

    def test_dato_ausente_no_se_inventa(self):
        cuchilla = self.gestor.data["maquinas"][0]["piezas"][1]
        cuchilla.pop("par_apriete")
        self.decir("Par de apriete del rodamiento de la cizalla")
        self.decir("¿Y las cuchillas?")
        self.assertIn("No tengo el dato de par de apriete para Cuchilla", self.respuestas[-1])
        self.assertNotIn("45", self.respuestas[-1])

    def test_catalogo_completo_por_voz(self):
        maquinas = self.gestor.data["maquinas"]
        piezas = [p for m in maquinas for p in m["piezas"]]
        self.assertEqual(len({p["id"] for p in piezas}), 20)
        self.assertEqual(len({p["referencia"] for p in piezas}), 20)
        for maquina in maquinas:
            self.assertEqual(len(maquina["piezas"]), 10)
            for pieza in maquina["piezas"]:
                cantidad = pieza["repuestos"]
                stock = {0: "No quedan", 1: "Queda 1 unidad"}.get(cantidad, f"Quedan {cantidad} unidades")
                for forma in (pieza["nombre"], pieza["plural"]):
                    for dato, esperado in (
                        ("referencia", pieza["referencia"]),
                        ("par de apriete", f"{pieza['par_apriete']} newton metro"),
                        ("repuestos", stock),
                    ):
                        with self.subTest(forma=forma, dato=dato):
                            self.decir(f"{dato} de {forma} de la {maquina['nombre']}")
                            self.assertIn(esperado, self.respuestas[-1])
                            self.assertIn(pieza["nombre"], self.respuestas[-1])

    def test_cambio_de_maquina_descarta_pieza_anterior(self):
        self.decir("Referencia de la cuchilla de la cizalla")
        self.decir("Quiero ver la plegadora")
        self.decir("¿Y su referencia?")
        self.assertIn("¿De qué pieza", self.respuestas[-1])
        self.decir("Las matrices")
        self.assertIn("MAT-001", self.respuestas[-1])

    def test_seguimiento_sin_ollama(self):
        for frase, esperado in (
            ("Referencia del rodamiento de la cizalla", "ROD-001"),
            ("No, me refería a las cuchillas", "CUC-001"),
            ("¿Cuántas hay?", "2 unidades"),
            ("Repite por favor", "2 unidades"),
            ("¿Cuántos rodamientos tenemos?", "4 unidades"),
            ("Confirmo", "ninguna operación pendiente"),
        ):
            emma = crear_emma(frase, "voz", 1.0)
            emma["interpretation"]["puede_interpretar"] = True
            self.voz.enviar_resultado(emma)
            self.assertIn(esperado, self.respuestas[-1])
        self.assertFalse(self.ruta.exists())

    def test_repetir_no_guarda_dos_veces(self):
        self.decir("Registra una incidencia del rodamiento de la cizalla dañado")
        pregunta = self.respuestas[-1]
        self.decir("Puedes repetirlo")
        self.assertEqual(self.respuestas[-1], pregunta)
        self.assertFalse(self.ruta.exists())
        self.decir("Confirmo")
        self.decir("Repite")
        with closing(sqlite3.connect(self.ruta)) as conexion:
            self.assertEqual(conexion.execute("SELECT COUNT(*) FROM registros").fetchone()[0], 1)

    def test_repetir_tras_cierre_no_recupera_contexto(self):
        self.decir("Referencia del rodamiento de la cizalla")
        self.gestor.cancelar_voz()
        self.decir("Repite")
        self.assertNotIn("ROD-001", self.respuestas[-1])

    def test_solo_guarda_con_confirmacion_explicita(self):
        consulta = "Registra una incidencia: el rodamiento de la cizalla está dañado."
        self.decir(consulta)
        self.assertEqual(self.gestor.state, "confirmando")
        self.assertFalse(self.ruta.exists())
        self.decir("confirmo", 0.55)
        self.assertFalse(self.ruta.exists())
        self.decir("No, esa no")
        self.assertFalse(self.ruta.exists())
        self.decir(consulta)
        self.decir("confirmo")
        self.assertTrue(self.ruta.exists())
        self.decir("confirmo")

        with closing(sqlite3.connect(self.ruta)) as conexion:
            fila = conexion.execute("SELECT tipo, maquina, pieza FROM registros").fetchall()
        self.assertEqual(fila, [("incidencia", "Cizalla", "Rodamiento")])

    def test_parte_conserva_el_dictado(self):
        self.decir("Registra el parte: Cambio de rodamiento en la cizalla, cuarenta minutos.")
        self.assertFalse(self.ruta.exists())
        self.decir("sí")
        with closing(sqlite3.connect(self.ruta)) as conexion:
            fila = conexion.execute("SELECT tipo, maquina, detalle FROM registros").fetchone()
        self.assertEqual(fila[:2], ("parte", "Cizalla"))
        self.assertIn("cuarenta minutos", fila[2])


if __name__ == "__main__":
    unittest.main()
