
from pathlib import Path
import re
import sqlite3
import unicodedata

from transitions import Machine
from .catalogo import list_machines, search_machine
from .estado_dialogo import EstadoDialogo
from .registros import guardar_registro
from .calibracion import umbrales


class InteractionManager:

    states = [
        "inactivo",
        "escuchando",
        "procesando",
        "confirmando",
        "ejecutando",
        "error"
    ]

    def reiniciar_intentos(self):
        self.try_nomatch = 0
        self.try_noinput = 0

    def __init__(self, *, ruta_registros=None):
        self.try_nomatch = 0
        self.try_noinput = 0
        self.max_try = 3
        self.data = list_machines()
        self.cmin, self.cmax = umbrales()
        self.machine_pendiente = None
        self.consulta_voz_pendiente = None
        self.contexto_voz = EstadoDialogo()
        self.ultima_respuesta_voz = None
        self.turno_voz = None
        self.ausencias_voz = 0
        self.max_ausencias_voz = 2
        self.ruta_registros = ruta_registros or Path(__file__).resolve().parents[1] / "data" / "registros.sqlite3"

        self.machine = Machine(
            model=self,
            states=self.states,
            initial="inactivo",
            auto_transitions=False
        )

        # Comenzar una interacción
        self.machine.add_transition(
            "iniciar_interaccion",
            "inactivo",
            "escuchando",
            after="reiniciar_intentos"
        )

        # Recibir una solicitud
        self.machine.add_transition(
            "recibir_solicitud", "escuchando", "procesando"
        )

        # La solicitud necesita confirmación
        self.machine.add_transition(
            "solicitar_confirmacion", "procesando", "confirmando"
        )

        # La solicitud puede ejecutarse
        self.machine.add_transition(
            "ejecutar", ["procesando", "confirmando"], "ejecutando"
        )

        # Terminar una operación
        self.machine.add_transition(
            "finalizar", "ejecutando", "inactivo"
        )

        # Volver a escuchar para corregir
        self.machine.add_transition(
            "reintentar", ["procesando", "confirmando"], "escuchando"
        )

        # Registrar un error
        self.machine.add_transition(
            "fallar",
            ["escuchando", "procesando", "confirmando", "ejecutando"],
            "error"
        )

        # Recuperarse de un error
        self.machine.add_transition(
            "recuperar", "error", "inactivo"
        )

        # Cancelar una operación
        self.machine.add_transition(
            "cancelar",
            ["escuchando", "procesando", "confirmando"],
            "inactivo"
        )

    def mostrar_estado(self):
        print("Estado actual:", self.state)

    # Evaluar los niveles de confianza de EMMA
    def evaluar_confianza(self, datos):

        confianza = datos["interpretation"]["confidence"]

        if confianza >= self.cmax:
            return "aceptar"

        elif confianza >= self.cmin:
            return "confirmar"

        else:
            return "rechazar"

    # Registrar una solicitud o confirmación no entendida
    def registrar_nomatch(self):

        if self.state not in ["procesando", "confirmando"]:
            return

        self.try_nomatch += 1

        print("Solicitud no entendida.")
        print("Intento:", self.try_nomatch, "de", self.max_try)

        if self.try_nomatch >= self.max_try:
            self.machine_pendiente = None
            self.fallar()

        elif self.state == "procesando":
            self.reintentar()

        else:
            print("Por favor, confirma con sí o no.")

    # Registrar cuando no se recibe ninguna respuesta
    def registrar_noinput(self):

        if self.state != "escuchando":
            return

        self.try_noinput += 1

        print("Noinput registrado:", self.try_noinput)

        if self.try_noinput >= self.max_try:
            self.fallar()
        else:
            print("No recibí respuesta. Puedes intentarlo otra vez.")

    # Recibir una interpretación EMMA enviada por el bus de eventos
    def recibir_emma(self, datos):

        # Comprobar si estamos esperando una confirmación
        if self.state == "confirmando":

            decision = self.evaluar_confianza(datos)

            # Confianza insuficiente: registrar Nomatch
            if decision != "aceptar":
                self.registrar_nomatch()
                self.mostrar_estado()
                return

            # Obtener la respuesta desde EMMA
            respuesta = datos["interpretation"]["text"]

            # Procesar la respuesta afirmativa o negativa
            self.responder_confirmacion(respuesta)
            return

        # Si el asistente está inactivo, iniciar una interacción
        if self.state == "inactivo":
            self.iniciar_interaccion()

        # Comprobar que podemos recibir una solicitud
        if self.state != "escuchando":
            print("No puedo recibir solicitudes en este estado:", self.state)
            return

        # Cambiar al estado procesando
        self.recibir_solicitud()

        # Obtener los datos de la interpretación EMMA
        texto = datos["interpretation"]["text"]
        decision = self.evaluar_confianza(datos)

        print("Interpretación recibida:", texto)
        print("Decisión:", decision)

        # Confianza baja: registrar Nomatch
        if decision == "rechazar":
            self.registrar_nomatch()
            self.mostrar_estado()
            return

        # Buscar la máquina solicitada
        machine = search_machine(self.data, texto)

        # Si la máquina no existe, volver a escuchar
        if machine is None:
            print("No se encontró la máquina:", texto)
            self.reintentar()
            self.mostrar_estado()
            return

        # Confianza media: solicitar confirmación
        if decision == "confirmar":
            self.machine_pendiente = machine
            self.solicitar_confirmacion()

            print("¿Te refieres a la máquina", machine["nombre"], "?")
            self.mostrar_estado()
            return

        # Confianza alta: ejecutar la consulta
        if decision == "aceptar":
            self.ejecutar()

            print("Máquina encontrada:", machine["nombre"])

            for pieza in machine["piezas"]:
                print("Pieza disponible:", pieza["nombre"])

            # Comunicar el resultado a la interfaz gráfica
            if hasattr(self, "bus"):
                self.bus.publicar(
                    "resultado_consulta",
                    {"machine": machine}
                )

            self.finalizar()
            self.mostrar_estado()

    # Procesar la respuesta a una confirmación
    def responder_confirmacion(self, respuesta):

        # Comprobar que estamos esperando una confirmación
        if self.state != "confirmando":
            print("No hay ninguna confirmación pendiente.")
            return

        # Normalizar la respuesta
        respuesta = respuesta.strip().lower()

        # El usuario confirma la máquina
        if respuesta in ["si", "sí"]:
            self.ejecutar()

            machine = self.machine_pendiente

            print("Máquina confirmada:", machine["nombre"])

            for pieza in machine["piezas"]:
                print("Pieza disponible:", pieza["nombre"])

            # Comunicar el resultado a la interfaz gráfica
            if hasattr(self, "bus"):
                self.bus.publicar(
                    "resultado_consulta",
                    {"machine": machine}
                )

            self.machine_pendiente = None
            self.finalizar()

        # El usuario rechaza la máquina
        elif respuesta == "no":
            print("Confirmación rechazada. Inténtalo nuevamente.")

            self.machine_pendiente = None
            self.reintentar()

        # La respuesta no es válida
        else:
            print("Respuesta de confirmación no válida.")
            self.registrar_nomatch()

        self.mostrar_estado()

    # Conectar el gestor con el bus de eventos
    def conectar_bus(self, bus):
        self.bus = bus

        self.bus.suscribir(
            "NewContextRequest",
            self.gestionar_contexto
        )

        self.bus.suscribir(
            "DoneNotification",
            self.gestionar_resultado
        )

    # Gestionar la solicitud de un nuevo contexto
    def gestionar_contexto(self, datos):

        if self.state != "inactivo":
            print("El asistente ya tiene una interacción activa.")
            return

        self.iniciar_interaccion()

        print("Nuevo contexto solicitado por:", datos["source"])

        self.bus.publicar(
            "StartRequest",
            {"target": datos["source"]}
        )

    # Procesar el resultado de un componente de modalidad
    def gestionar_resultado(self, datos):

        print("Resultado recibido de:", datos["source"])

        interpretacion = datos["emma"]

        if datos["source"] == "voz":
            self._evento_voz(interpretacion)
        else:
            self.recibir_emma(interpretacion)

    @staticmethod
    def _palabras(texto):
        texto = unicodedata.normalize("NFKD", texto.casefold())
        texto = "".join(letra for letra in texto if not unicodedata.combining(letra))
        return re.findall(r"\w+", texto)

    def cancelar_voz(self):
        self.ausencias_voz = 0
        self.contexto_voz.reiniciar()
        self.ultima_respuesta_voz = None
        self.interrumpir_voz()
        if self.state == "escuchando":
            self.cancelar()

    def interrumpir_voz(self):
        if self.consulta_voz_pendiente is not None:
            self.consulta_voz_pendiente = None
            self.ultima_respuesta_voz = None
            self.reintentar()

    def _evento_voz(self, emma):
        """Resolver el ciclo de escucha antes de interpretar órdenes o confirmar."""
        entrada = emma["interpretation"]
        self.turno_voz = emma.get("turno")
        evento = entrada.get("evento", "consulta")
        if evento == "fin_audio":
            self.cancelar_voz()
            return
        if evento == "interrupcion":
            self.interrumpir_voz()
            if "frases_oidas" in entrada:
                self.ultima_respuesta_voz = " ".join(entrada["frases_oidas"]) or None
            return
        if evento in ("silencio", "sin_reconocimiento"):
            self.ausencias_voz += 1
            if self.ausencias_voz >= self.max_ausencias_voz:
                self.cancelar_voz()
                self._responder_voz("Volveré a esperar mi nombre.", seguir=False)
            elif self.consulta_voz_pendiente is not None:
                self._responder_voz("Sigo esperando tu confirmación. Di confirmo o cancela.")
            else:
                motivo = "No te he oído." if evento == "silencio" else "No entendí la frase."
                self._responder_voz(motivo + " ¿Puedes repetirla?")
            return

        self.ausencias_voz = 0
        if evento == "despedida":
            self.cancelar_voz()
            self._responder_voz("Hasta luego. Para volver a hablar, di Hola Paco.", seguir=False)
        elif evento == "activacion":
            self.cancelar_voz()
            if entrada["text"]:
                self.gestionar_voz(emma)
            else:
                nombres = " y ".join(m["nombre"] for m in self.data["maquinas"])
                self._responder_voz(f"¡Hola! Puedes consultar {nombres}. ¿En qué te ayudo?", "escuchando")
        elif evento == "consulta":
            self.gestionar_voz(emma)
        else:
            self._responder_voz("No reconocí ese evento.", "error")

    def gestionar_voz(self, emma):
        """Interpretar consultas y confirmaciones en la máquina de estados."""
        interpretacion = emma["interpretation"]
        palabras = self._palabras(interpretacion["text"])
        confianza = self.evaluar_confianza(emma)
        frase = " ".join(palabras)
        if confianza != "rechazar" and frase in {
            "repite", "repitelo", "repite por favor", "puedes repetir", "puedes repetirlo",
            "me lo repites", "otra vez",
        }:
            # Repetir solo el mensaje, nunca la acción que lo produjo.
            self._responder_voz(self.ultima_respuesta_voz or "Todavía no tengo una respuesta para repetir.")
            return
        if self.consulta_voz_pendiente is not None:
            consulta = self.consulta_voz_pendiente
            es_guardado = consulta[-1] is not None
            respuesta = " ".join(palabras)
            afirmativa = respuesta in {"si", "confirmo", "confirmado", "si confirmo", "si por favor"}
            if not es_guardado:
                afirmativa = afirmativa or respuesta in {"si esa", "si esa es", "si es esa", "correcto"}
            puede_confirmar = confianza == "aceptar" or (
                not es_guardado and confianza == "confirmar"
            )
            if afirmativa and puede_confirmar:
                self.consulta_voz_pendiente = None
                self._ejecutar_voz(*consulta)
            elif confianza != "rechazar" and respuesta in {"no", "no esa no", "cancela", "cancelar", "no gracias", "cancela la operacion", "cancelar la operacion", "no lo guardes", "no guardes"}:
                self.interrumpir_voz()
                self.cancelar()
                self._responder_voz("Consulta cancelada.")
            else:
                self.registrar_nomatch()
                if self.state == "error":
                    self.consulta_voz_pendiente = None
                    self.recuperar()
                    self._responder_voz("No pude confirmar la consulta.")
                else:
                    instruccion = "Di «sí, confirmo» para guardar o «cancela»." if es_guardado else "Di «confirmo» o «cancela»."
                    self._responder_voz(f"No oí bien la confirmación. {instruccion}")
            return

        if self.state == "inactivo":
            self.iniciar_interaccion()
        if self.state != "escuchando":
            self._responder_voz("Hay otra interacción pendiente.")
            return

        self.recibir_solicitud()
        if confianza == "rechazar":
            self.registrar_nomatch()
            if self.state == "error":
                self.recuperar()
            self._responder_voz("No he entendido bien. ¿Puedes repetirlo?", "error")
            return

        if frase in {"confirmo", "si confirmo", "confirmado", "si", "si por favor"}:
            self.cancelar()
            self._responder_voz("No hay ninguna operación pendiente de confirmación.")
            return

        transcripcion = interpretacion.get("propuesta") or interpretacion["text"]
        texto = " " + " ".join(self._palabras(transcripcion)) + " "
        if frase in {"cancela", "cancelar", "no esa no", "cancela la operacion", "cancelar la operacion"}:
            self.reintentar()
            self.cancelar()
            self._responder_voz("Operación cancelada.")
            return

        if (" incidencia " in texto or " parte " in texto) and (
            frase.startswith(("no ", "cancela ", "cancelar ")) or " no guardes " in texto
        ):
            self.cancelar()
            self._responder_voz("No se guardó ningún registro.")
            return

        mencionadas = [
            maquina for maquina in self.data["maquinas"]
            if " " + " ".join(self._palabras(maquina["nombre"])) + " " in texto
        ]
        consulta = self._identificar_accion_voz(transcripcion, texto, mencionadas)
        if consulta is not None:
            maquina, respuesta, pieza, _, registro = consulta
            misma_maquina = (
                maquina is not None
                and maquina["nombre"] == self.contexto_voz.confirmados["maquina"]
            )
            consulta_contextual = misma_maquina and not interpretacion.get("propuesta")
            requiere_confirmacion = confianza == "confirmar" and not consulta_contextual
            if registro is not None or requiere_confirmacion:
                self.consulta_voz_pendiente = consulta
                self.solicitar_confirmacion()
                if registro is not None:
                    self._responder_voz(f"{respuesta} ¿Lo guardo?")
                elif maquina is not None and pieza is not None:
                    self._responder_voz(f"¿Te refieres a {pieza} de {maquina['nombre']}?")
                elif maquina is not None:
                    self._responder_voz(f"¿Te refieres a {maquina['nombre']}?")
                else:
                    self._responder_voz("¿Quieres que haga ese cambio en pantalla?")
                return
            self._ejecutar_voz(*consulta)
            return

        if interpretacion.get("puede_interpretar"):
            self.reintentar()
            self.bus.publicar("respuesta_voz", {
                "interpretar": True, "turno": self.turno_voz,
                "contexto": self.contexto_voz.confirmados.copy(),
                "catalogo": self.data,
            })
            return

        self.registrar_nomatch()
        if self.state == "error":
            self.recuperar()
        maquina = self.contexto_voz.confirmados["maquina"]
        if maquina:
            self._responder_voz(f"Seguimos con {maquina}. ¿Quieres ver las piezas, el despiece o algún dato de una pieza?")
        else:
            self._responder_voz("¿Sobre qué máquina quieres saber más?")

    def _identificar_accion_voz(self, transcripcion, texto, maquinas):
        navegacion = {
            " siguiente pagina ": ("siguiente", "Paso a la vista siguiente."),
            " pagina anterior ": ("anterior", "Vuelvo a la vista anterior."),
            " ampliar ": ("ampliar", "Amplío la vista."),
            " reducir ": ("reducir", "Reduzco la vista."),
        }
        texto_navegacion = texto.replace(" amplia ", " ampliar ").replace(" reduce ", " reducir ")
        for expresion, (accion, respuesta) in navegacion.items():
            if expresion in texto_navegacion and not any(
                orden in texto for orden in (" parte ", " incidencia ")
            ):
                return None, respuesta, None, accion, None

        if " parte " in texto and " incidencia " in texto:
            return None

        if " parte " in texto and any(
            orden in texto for orden in (" registra ", " dicta ", " anade ", " guarda ", " anota ")
        ):
            detalle = re.split(r"\bparte(?: de trabajo)?\b[\s:,.]*", transcripcion, maxsplit=1, flags=re.IGNORECASE)[-1].strip()
            if detalle and len(maquinas) <= 1 and "no" not in texto.split(" parte ")[0].split():
                maquina = maquinas[0] if maquinas else None
                return maquina, f"Parte preparado: {detalle}.", None, "parte", {"detalle": detalle}
            return None

        return self._identificar_consulta_voz(texto, maquinas)

    def _identificar_consulta_voz(self, texto, maquinas):
        if not maquinas:
            # Una pieza inequívoca permite cambiar de máquina sin arrastrar la anterior.
            candidatas = [
                m for m in self.data["maquinas"]
                if any(" " + " ".join(self._palabras(forma)) + " " in texto
                       for p in m["piezas"] for forma in (p["nombre"], p.get("plural")) if forma)
            ]
            if len(candidatas) == 1 and " incidencia " not in texto:
                maquinas = candidatas
            elif len(candidatas) > 1:
                return None
        if not maquinas:
            nombre = self.contexto_voz.confirmados["maquina"]
            if nombre:
                maquinas = [search_machine(self.data, nombre)]
        if len(maquinas) != 1:
            return None

        maquina = maquinas[0]
        nombre = maquina["nombre"]
        piezas = maquina["piezas"]
        # Las correcciones solo recuperan consultas de lectura del turno anterior.
        # Nunca convertir una corrección en una operación de escritura.
        correccion = re.fullmatch(
            r"(?:no (?:esa no )?(?:(?:me referia a|queria decir|quise decir) )?|me referia a |queria decir |quise decir )(.+)",
            texto.strip(),
        )
        if correccion and not any(x in texto for x in (" incidencia ", " parte ")):
            texto = " " + correccion.group(1) + " "

        # Aceptar las formas habladas del catálogo sin confundir piezas.
        coincidencias = []
        seguimiento = False
        for pieza in piezas:
            for variante in (pieza["nombre"], pieza.get("plural")):
                if not variante:
                    continue
                forma = " ".join(self._palabras(variante))
                if f" {forma} " in texto:
                    coincidencias.append(pieza)
                    seguimiento = bool(re.fullmatch(
                        r"(?:y )?(?:de |del )?(?:(?:la|las|el|los) )?" + re.escape(forma),
                        texto.strip(),
                    ))
                    break

        if " incidencia " in texto and " no " not in texto and any(
            orden in texto for orden in (" registra ", " anade ", " guarda ")
        ):
            if len(coincidencias) != 1:
                return None
            estados = {" desgastada ": "desgastada",
                       " danado ": "dañado", " danada ": "dañada", " desgaste ": "desgaste", " desgastado ": "desgastado"}
            condiciones = {valor for indicio, valor in estados.items() if indicio in texto}
            if len(condiciones) != 1:
                return None
            pieza = coincidencias[0]["nombre"]
            detalle = condiciones.pop()
            return (
                maquina, f"Incidencia preparada para {pieza} de {nombre}: {detalle}.",
                pieza, "incidencia", {"detalle": detalle},
            )

        if re.fullmatch(r"(?:y )?cuant[ao]s (?:hay|tenemos)(?: disponibles)?", texto.strip()) or (
            coincidencias and re.search(r" cuant[ao]s .+ (?:hay|tenemos) ", texto)
        ):
            texto += "repuestos "

        datos_tecnicos = (
            ("par_apriete", "par de apriete", " newton metro", (" par ", " pares ", " apriete ", " aprietes ")),
            ("referencia", "referencia", "", (" referencia ", " codigo ", " identificador ")),
            ("repuestos", "existencias de repuestos", " unidades", (" repuesto ", " repuestos ", " existencias ", " quedan ", " stock ", " almacen ")),
        )
        contexto = self.contexto_voz.confirmados
        misma_maquina = contexto["maquina"] == nombre
        for campo, etiqueta, unidad, indicios in datos_tecnicos:
            tarea = "consultar_" + campo
            # «¿Y las cuchillas?» conserva el dato solicitado en el turno anterior.
            repetir = seguimiento and misma_maquina and contexto["tarea"] in (tarea, "aclarar_" + campo)
            if not repetir and not any(indicio in texto for indicio in indicios):
                continue
            if not coincidencias and misma_maquina and not (contexto["tarea"] or "").startswith("aclarar_"):
                # Solo reutilizar la pieza cuando la consulta omite su nombre.
                comunes = set("y que cual cuantos cuantas es hay tenemos disponibles tiene tienen su sus el la los las de del en me dices dime dame por favor esa ese pieza piezas par pares apriete aprietes referencia codigo identificador repuesto repuestos existencias quedan stock almacen".split())
                if set(texto.split()) <= comunes and contexto["pieza"]:
                    coincidencias = [p for p in piezas if p["nombre"] == contexto["pieza"]]
            if len(coincidencias) != 1:
                opciones = " o ".join(p["nombre"] for p in (coincidencias or piezas)[:2])
                return maquina, f"¿De qué pieza de {nombre} quieres saber el dato? Puedes decir {opciones}.", None, "aclarar_" + campo, None
            pieza = coincidencias[0]
            valor = pieza.get(campo)
            if valor is None:
                respuesta = f"No tengo el dato de {etiqueta} para {pieza['nombre']} de {nombre}."
            elif campo == "par_apriete":
                respuesta = f"El par de apriete simulado para {pieza['nombre']} de {nombre} es de {valor}{unidad}."
            elif campo == "referencia":
                respuesta = f"La referencia de {pieza['nombre']} de {nombre} es {valor}."
            elif valor == 0:
                respuesta = f"No quedan repuestos de {pieza['nombre']} de {nombre}."
            elif valor == 1:
                respuesta = f"Queda 1 unidad de {pieza['nombre']} de {nombre}."
            else:
                respuesta = f"Quedan {valor} unidades de {pieza['nombre']} de {nombre}."
            return maquina, respuesta, pieza["nombre"], tarea, None

        nombre_normalizado = " ".join(self._palabras(nombre))
        if " despiece " in texto:
            return maquina, f"Te muestro el despiece disponible de {nombre}.", None, "mostrar_despiece", None
        if any(expresion in texto for expresion in (
            " piezas ", " componentes ", " partes ", " que tiene ", " que lleva ",
            " que trae ", " de que se compone ",
        )):
            lista = ", ".join(pieza["nombre"] for pieza in piezas)
            return maquina, f"{nombre} tiene estas piezas: {lista}.", None, "consultar_piezas", None

        if nombre_normalizado in texto.strip() and (
            texto.strip() in (nombre_normalizado, f"y la {nombre_normalizado}") or any(
                expresion in texto for expresion in (
                    " quiero ", " ver ", " consulta ", " consultar ", " saber ",
                    " hablame ", " hablemos ", " cuentame ", " veamos ", " muestrame ", " prefiero ",
                )
            )
        ):
            return maquina, f"Claro, vamos con {nombre}. ¿Qué quieres saber de esa máquina?", None, "seleccionar_maquina", None
        return None

    def _ejecutar_voz(self, maquina, respuesta, pieza, tarea, registro):
        # Un guardado solo puede llegar desde una confirmación reconocida.
        if registro is not None and self.state != "confirmando":
            raise RuntimeError("El guardado necesita confirmación.")
        self.ejecutar()
        nombre = maquina["nombre"] if maquina else None
        if registro is not None:
            try:
                identificador = guardar_registro(self.ruta_registros, tarea, nombre, pieza, registro["detalle"])
            except (OSError, sqlite3.Error):
                self.fallar()
                self.recuperar()
                self._responder_voz("No pude guardar el registro. Inténtalo otra vez.")
                return
            respuesta = f"Registro guardado. Su número es {identificador}."
        elif maquina is not None:
            self.bus.publicar("resultado_consulta", {"machine": maquina, "tarea": tarea, "pieza": pieza})
        else:
            self.bus.publicar("navegacion_voz", {"accion": tarea})
        self.contexto_voz.confirmar(maquina=nombre, pieza=pieza, tarea=tarea)
        self.finalizar()
        self._responder_voz(respuesta, "confirmado")

    def _responder_voz(self, texto, tono=None, *, seguir=True):
        self.ultima_respuesta_voz = texto if seguir else None
        self.bus.publicar("respuesta_voz", {"texto": texto, "tono": tono, "seguir": seguir, "turno": self.turno_voz})
