"""Estado estructurado del diálogo de Asistente Paco.

Guarda fuera del modelo de lenguaje los datos que el usuario ya confirmó.
Este módulo no ejecuta acciones ni sustituye las confirmaciones de seguridad
que debe realizar InteractionManager.
"""

import json


class EstadoDialogo:
    """Conservar el contexto confirmado durante una conversación."""

    def __init__(self):
        # El modelo podrá consultar esta información, pero no modificarla solo.
        self.confirmados = {
            "maquina": None,
            "pieza": None,
            "tarea": None,
        }

    def confirmar(self, maquina=None, pieza=None, tarea=None):
        """Registrar valores que nuestro código ya validó con el usuario."""
        cambios = {
            "maquina": maquina,
            "pieza": pieza,
            "tarea": tarea,
        }

        for campo, valor in cambios.items():
            if valor is None:
                continue
            if not isinstance(valor, str) or not valor.strip():
                raise ValueError(f"El campo {campo} debe ser texto no vacío.")

            valor = valor.strip()

            # Si cambiamos de máquina, la pieza anterior deja de ser válida.
            if campo == "maquina" and self.confirmados["maquina"] != valor:
                self.confirmados["pieza"] = None

            self.confirmados[campo] = valor

    def obtener_json(self):
        """Devolver el contexto JSON que enviaremos a Qwen en cada turno."""
        return json.dumps(self.confirmados, ensure_ascii=False)

    def reiniciar(self):
        """Borrar el contexto al terminar la conversación."""
        self.__init__()


if __name__ == "__main__":
    # Prueba independiente: todavía no toca el LLM ni la interfaz.
    estado = EstadoDialogo()
    estado.confirmar(maquina="Cizalla")
    print("Después de consultar la máquina:", estado.obtener_json())

    estado.confirmar(pieza="Rodamiento")
    print("Después de seleccionar la pieza:", estado.obtener_json())

    estado.confirmar(maquina="Plegadora")
    print("Al cambiar de máquina:", estado.obtener_json())
