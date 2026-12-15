"""Persistencia local de incidencias y partes confirmados."""

from contextlib import closing
import sqlite3


def guardar_registro(ruta, tipo, maquina, pieza, detalle):
    """Guardar un registro dentro de una transacción y devolver su identificador."""
    with closing(sqlite3.connect(ruta)) as conexion, conexion:
        conexion.execute("""
            CREATE TABLE IF NOT EXISTS registros (
                id INTEGER PRIMARY KEY,
                tipo TEXT NOT NULL CHECK (tipo IN ('incidencia', 'parte')),
                maquina TEXT,
                pieza TEXT,
                detalle TEXT NOT NULL,
                creado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        registro = conexion.execute(
            "INSERT INTO registros(tipo, maquina, pieza, detalle) VALUES (?, ?, ?, ?)",
            (tipo, maquina, pieza, detalle),
        )
        return registro.lastrowid
