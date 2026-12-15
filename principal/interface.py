
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QStackedWidget,
    QScrollArea,
    QFrame,
    QComboBox,
    QCheckBox
)

from .catalogo import list_machines
from .interaction_manager import InteractionManager
from .events import EventBus
from .emma import crear_emma, evento_voz
from .modality_component import ModalityComponent
from .voz_qt import VozQt


# Detectar cuando el usuario cambia el tamaño de la ventana.
# Así podemos reorganizar las tarjetas al maximizar o reducir la ventana.
class VentanaPrincipal(QWidget):

    def __init__(self):
        super().__init__()
        self.al_redimensionar = None
        self.al_cerrar = None

    def closeEvent(self, evento):
        if self.al_cerrar and not self.al_cerrar():
            evento.ignore()
            return
        super().closeEvent(evento)

    def resizeEvent(self, evento):
        super().resizeEvent(evento)

        if self.al_redimensionar is not None:
            self.al_redimensionar()


def main():

    # Crear el bus de eventos y el gestor
    bus = EventBus()
    gestor = InteractionManager()

    # Conectar el gestor con el bus
    gestor.conectar_bus(bus)

    # Crear el componente de modalidad de teclado
    teclado = ModalityComponent("teclado", bus)

    # Crear la aplicación y la ventana
    app = QApplication(sys.argv)

    ventana = VentanaPrincipal()
    ventana.setWindowTitle("Asistente Aceros Paco S.L.")
    ventana.resize(750, 550)

    diseño = QVBoxLayout()

    titulo = QLabel("Bienvenido a Aceros Paco S.L.")
    diseño.addWidget(titulo)

    estado = QLabel("Estado: " + gestor.state)
    estado.setWordWrap(True)
    estado.setTextFormat(Qt.PlainText)
    entendido = QLabel()
    entendido.setTextFormat(Qt.PlainText)
    entendido.setWordWrap(True)
    entendido.setAccessibleName("Última transcripción y confianza")
    entendido.hide()
    espectrograma = QLabel()
    espectrograma.setAccessibleName("Espectrograma de la última frase")
    espectrograma.hide()
    diseño.addWidget(estado)
    diseño.addWidget(entendido)

    # ---------------- CONTROLES DE ACCESIBILIDAD ----------------

    # Guardar el tamaño original de la fuente para que el 100 %
    # corresponda al tamaño normal del equipo del usuario.
    fuente_original = app.font()
    tamaño_original = fuente_original.pointSizeF()

    if tamaño_original <= 0:
        tamaño_original = 10

    zoom_actual = [100]

    # Primer grupo de controles: disminuir, consultar y aumentar el zoom.
    fila_zoom = QHBoxLayout()
    fila_zoom.addWidget(QLabel("Zoom:"))

    boton_menos = QPushButton("−")
    boton_menos.setAccessibleName("Disminuir zoom")
    fila_zoom.addWidget(boton_menos)

    etiqueta_zoom = QLabel("100 %")
    etiqueta_zoom.setAlignment(Qt.AlignCenter)
    etiqueta_zoom.setAccessibleName("Porcentaje de zoom actual")
    fila_zoom.addWidget(etiqueta_zoom)

    boton_mas = QPushButton("+")
    boton_mas.setAccessibleName("Aumentar zoom")
    fila_zoom.addWidget(boton_mas)

    diseño.addLayout(fila_zoom)

    # Segundo grupo: restablecer tamaño y activar pantalla completa.
    fila_ventana = QHBoxLayout()

    boton_restablecer = QPushButton("Restablecer 100 %")
    boton_restablecer.setAccessibleName("Restablecer zoom al 100 por ciento")
    fila_ventana.addWidget(boton_restablecer)

    boton_pantalla_completa = QPushButton("Pantalla completa (F11)")
    boton_pantalla_completa.setAccessibleName("Activar o salir de pantalla completa")
    fila_ventana.addWidget(boton_pantalla_completa)

    diseño.addLayout(fila_ventana)

    # QStackedWidget permite tener varias páginas dentro de la misma ventana.
    # Página 0: catálogo de máquinas.
    # Página 1: piezas de la máquina consultada.
    paginas = QStackedWidget()
    diseño.addWidget(paginas)

    # Localizar la carpeta raíz para encontrar las imágenes,
    # independientemente de dónde se ejecute el programa.
    ruta_proyecto = Path(__file__).resolve().parent.parent

    # Mostrar una imagen de una máquina tomando la ruta desde machines.json.
    # Si no existe, se informa en la etiqueta en lugar de producir un error.
    def colocar_imagen(etiqueta, maquina, ancho, alto):
        etiqueta.clear()
        etiqueta.setAlignment(Qt.AlignCenter)
        etiqueta.setFixedSize(ancho, alto)
        etiqueta.setAccessibleName(
            "Imagen de la máquina " + maquina["nombre"]
        )

        ruta_imagen = maquina.get("imagen", "")

        if not ruta_imagen:
            etiqueta.setText("Sin imagen")
            return

        ruta_archivo = Path(ruta_imagen)

        if not ruta_archivo.is_absolute():
            ruta_archivo = ruta_proyecto / ruta_archivo

        imagen = QPixmap(str(ruta_archivo))

        if imagen.isNull():
            etiqueta.setText("Imagen no encontrada")
            return

        # Ajustar el tamaño sin deformar la fotografía.
        etiqueta.setPixmap(
            imagen.scaled(
                ancho,
                alto,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation
            )
        )

    # ---------------- PÁGINA 1: CATÁLOGO DE MÁQUINAS ----------------

    pagina_catalogo = QWidget()
    diseño_pagina_catalogo = QVBoxLayout(pagina_catalogo)
    diseño_pagina_catalogo.setContentsMargins(0, 0, 0, 0)

    # Crear un área desplazable para TODA la página de catálogo.
    # Así, a 200 % también se puede llegar a los controles de audio y gestos.
    area_maquinas = QScrollArea()
    area_maquinas.setWidgetResizable(True)
    area_maquinas.setAccessibleName("Catálogo de máquinas y modalidades")
    diseño_pagina_catalogo.addWidget(area_maquinas)

    contenedor_maquinas = QWidget()
    diseño_catalogo = QVBoxLayout(contenedor_maquinas)

    subtitulo = QLabel("Máquinas disponibles:")
    diseño_catalogo.addWidget(subtitulo)

    # Crear la lista de máquinas como tarjetas con imagen y botón Consultar.
    # Las tarjetas están dentro del área desplazable.
    diseño_maquinas = QVBoxLayout()
    diseño_catalogo.addLayout(diseño_maquinas)

    data = list_machines()

    # Guardar las tarjetas para cambiar su orientación cuando haya zoom.
    tarjetas = []

    for maquina in data["maquinas"]:

        # Crear una tarjeta para cada máquina.
        tarjeta = QFrame()
        tarjeta.setFrameShape(QFrame.StyledPanel)

        # QBoxLayout permite colocar imagen y texto lado a lado
        # o uno debajo del otro según el espacio disponible.
        fila_tarjeta = QBoxLayout(QBoxLayout.LeftToRight, tarjeta)

        # Mostrar la imagen de la máquina.
        imagen_maquina = QLabel()
        colocar_imagen(imagen_maquina, maquina, 170, 110)
        fila_tarjeta.addWidget(imagen_maquina)

        # Crear una sección para el nombre y el botón.
        informacion = QVBoxLayout()

        nombre_maquina = QLabel(maquina["nombre"])
        nombre_maquina.setWordWrap(True)
        informacion.addWidget(nombre_maquina)

        # El botón consulta la máquina por EventBus,
        # no directamente en el catálogo.
        boton_consultar = QPushButton("Consultar")
        boton_consultar.setMinimumHeight(36)
        boton_consultar.setAccessibleName(
            "Consultar máquina " + maquina["nombre"]
        )

        # El parámetro 'nombre' conserva la máquina de esta tarjeta
        # y evita que todos los botones consulten la última máquina.
        boton_consultar.clicked.connect(
            lambda checked=False, nombre=maquina["nombre"]:
                mostrar_piezas(nombre)
        )

        informacion.addWidget(boton_consultar)
        informacion.addStretch()

        fila_tarjeta.addLayout(informacion)
        diseño_maquinas.addWidget(tarjeta)

        tarjetas.append((fila_tarjeta, imagen_maquina, maquina, boton_consultar))

    # ---------------- BOTONES DE AUDIO Y GESTOS ----------------

    # Esta sección se añade DESPUÉS de la lista de tarjetas.
    # Está debajo del catálogo, no dentro de ninguna tarjeta de máquina.
    # Al 200 %, toda la página tiene desplazamiento vertical.
    titulo_modalidades = QLabel("Modalidades de interacción:")
    diseño_catalogo.addWidget(titulo_modalidades)

    # QBoxLayout permite poner los botones en una fila o en columna.
    fila_modalidades = QBoxLayout(QBoxLayout.LeftToRight)

    # Botón de audio: setCheckable(True) permite mantener
    # un estado de activado/desactivado entre pulsaciones.
    boton_audio = QPushButton("Activar audio")
    boton_audio.setCheckable(True)
    boton_audio.setMinimumHeight(42)
    boton_audio.setAccessibleName("Activar o desactivar audio")
    diseño.addWidget(boton_audio)

    selector_vad = QComboBox()
    selector_vad.setAccessibleName("Detector de actividad de voz")
    selector_vad.addItem("VAD neuronal (Silero)", "silero")
    selector_vad.addItem("VAD por energía", "energia")
    fila_modalidades.addWidget(selector_vad)

    auriculares = QCheckBox("Permitir interrupción con auriculares")
    auriculares.setAccessibleName("Permitir interrupción de voz con auriculares")

    # Botón de gestos: funciona como un segundo interruptor,
    # independiente del estado del botón de audio.
    boton_gestos = QPushButton("Activar gestos")
    boton_gestos.setCheckable(True)
    boton_gestos.setMinimumHeight(42)
    boton_gestos.setAccessibleName("Activar o desactivar gestos")
    fila_modalidades.addWidget(boton_gestos)

    diseño_catalogo.addLayout(fila_modalidades)

    # Etiqueta que informa qué modalidades están seleccionadas.
    estado_modalidades = QLabel(
        "Audio: desactivado | Gestos: desactivados"
    )
    estado_modalidades.setWordWrap(True)
    diseño_catalogo.addWidget(estado_modalidades)
    diseño_catalogo.addStretch()

    # Actualizar los textos de ambos botones y el indicador inferior.
    # El control de gestos se reserva para el siguiente hito.
    def actualizar_modalidades(_=False):

        audio_activo = boton_audio.isChecked()
        gestos_activos = boton_gestos.isChecked()

        boton_audio.setText(
            "Desactivar audio" if audio_activo else "Activar audio"
        )

        boton_gestos.setText(
            "Desactivar gestos" if gestos_activos else "Activar gestos"
        )

        texto_audio = "activado" if audio_activo else "desactivado"
        texto_gestos = "activados" if gestos_activos else "desactivados"

        estado_modalidades.setText(
            f"Audio: {texto_audio} | Gestos: {texto_gestos}"
        )

    # La señal toggled se emite cuando cambia el estado del botón.
    boton_audio.toggled.connect(actualizar_modalidades)
    boton_gestos.toggled.connect(actualizar_modalidades)

    area_maquinas.setWidget(contenedor_maquinas)

    # Guardar la primera página en el contenedor de pantallas.
    diseño.addWidget(auriculares)
    paginas.addWidget(pagina_catalogo)

    # ---------------- PÁGINA 2: DETALLES DE LA MÁQUINA ----------------

    # También hacemos desplazable la pantalla de detalles, para que
    # la imagen, las piezas y el botón Volver no desaparezcan al 200 %.
    pagina_detalle = QScrollArea()
    pagina_detalle.setWidgetResizable(True)
    pagina_detalle.setAccessibleName("Detalles de la máquina y sus piezas")

    contenedor_detalle = QWidget()
    diseño_detalle = QVBoxLayout(contenedor_detalle)

    # Estos elementos se actualizan cuando el gestor encuentra una máquina.
    nombre_detalle = QLabel("Detalles de la máquina")
    nombre_detalle.setWordWrap(True)
    diseño_detalle.addWidget(nombre_detalle)

    imagen_detalle = QLabel()
    imagen_detalle.setAlignment(Qt.AlignCenter)
    diseño_detalle.addWidget(imagen_detalle)

    # Crear la lista de piezas.
    nombre_de_pieza = QLabel("Piezas disponibles:")
    diseño_detalle.addWidget(nombre_de_pieza)

    lista_piezas = QListWidget()
    lista_piezas.setWordWrap(True)
    lista_piezas.setAccessibleName("Lista de piezas disponibles")
    diseño_detalle.addWidget(lista_piezas)

    # Este botón regresa al catálogo sin abrir otra ventana.
    boton_volver = QPushButton("Volver a las máquinas")
    boton_volver.setMinimumHeight(36)
    boton_volver.setAccessibleName("Volver al catálogo de máquinas")

    boton_volver.clicked.connect(
        lambda: paginas.setCurrentWidget(pagina_catalogo)
    )

    diseño_detalle.addWidget(boton_volver)
    diseño_detalle.addStretch()

    pagina_detalle.setWidget(contenedor_detalle)
    paginas.addWidget(pagina_detalle)

    # ---------------- ZOOM Y DISEÑO ADAPTABLE ----------------

    # Guardar la última máquina consultada para redibujar su imagen
    # al cambiar el tamaño de la interfaz.
    maquina_actual = [None]
    pagina_piezas = [0]
    por_pagina = 5

    # Reorganizar las tarjetas según el ancho disponible y el zoom.
    # Si no caben en horizontal, la imagen aparece encima del botón.
    def actualizar_disposicion():
        factor = zoom_actual[0] / 100
        ancho_disponible = area_maquinas.viewport().width()

        if ancho_disponible <= 0:
            ancho_disponible = ventana.width() - 40

        apilar = ancho_disponible < 580 * factor
        direccion = (
            QBoxLayout.TopToBottom if apilar else QBoxLayout.LeftToRight
        )

        for fila_tarjeta, _, _, _ in tarjetas:
            if fila_tarjeta.direction() != direccion:
                fila_tarjeta.setDirection(direccion)

        # Los botones de audio y gestos también se apilan si falta ancho.
        if fila_modalidades.direction() != direccion:
            fila_modalidades.setDirection(direccion)

    # Adaptar fuentes, botones e imágenes al porcentaje seleccionado.
    def aplicar_zoom():
        factor = zoom_actual[0] / 100

        # Cambiar la fuente de todos los controles que heredan
        # la fuente de QApplication.
        fuente = app.font()
        fuente.setPointSizeF(tamaño_original * factor)
        app.setFont(fuente)

        etiqueta_zoom.setText(f"{zoom_actual[0]} %")

        # Evitar salir del intervalo de zoom permitido.
        boton_menos.setEnabled(zoom_actual[0] > 100)
        boton_mas.setEnabled(zoom_actual[0] < 200)

        # Agrandar botones para que sigan siendo cómodos de pulsar.
        for boton in (
            boton_menos,
            boton_mas,
            boton_restablecer,
            boton_pantalla_completa,
            boton_volver
        ):
            boton.setMinimumHeight(round(36 * factor))

        for boton in (boton_audio, boton_gestos):
            boton.setMinimumHeight(round(42 * factor))

        # Ajustar las imágenes sin superar el espacio horizontal disponible.
        ancho_catalogo = max(120, area_maquinas.viewport().width() - 50)
        ancho_tarjeta = min(round(170 * factor), ancho_catalogo)
        alto_tarjeta = round(110 * factor)

        for _, imagen_maquina, maquina, boton_consultar in tarjetas:
            colocar_imagen(
                imagen_maquina, maquina, ancho_tarjeta, alto_tarjeta
            )
            boton_consultar.setMinimumHeight(round(36 * factor))

        ancho_detalle = max(120, pagina_detalle.viewport().width() - 50)
        ancho_foto_detalle = min(round(320 * factor), ancho_detalle)

        if maquina_actual[0] is not None:
            colocar_imagen(
                imagen_detalle,
                maquina_actual[0],
                ancho_foto_detalle,
                round(170 * factor)
            )

        # La lista mantiene altura suficiente y permite desplazamiento.
        lista_piezas.setFixedHeight(round(160 * factor))

        actualizar_disposicion()

    # Limitar el zoom a los valores entre 100 % y 200 %.
    def cambiar_zoom(cantidad):
        nuevo_zoom = max(100, min(200, zoom_actual[0] + cantidad))

        if nuevo_zoom != zoom_actual[0]:
            zoom_actual[0] = nuevo_zoom
            aplicar_zoom()

    def restablecer_zoom():
        zoom_actual[0] = 100
        aplicar_zoom()

    boton_menos.clicked.connect(lambda: cambiar_zoom(-25))
    boton_mas.clicked.connect(lambda: cambiar_zoom(25))
    boton_restablecer.clicked.connect(restablecer_zoom)

    # Alternar pantalla completa con F11 o desde el botón.
    # Se recuerda si la ventana estaba maximizada antes de entrar.
    maximizada_antes = [False]

    def alternar_pantalla_completa():
        if ventana.isFullScreen():
            if maximizada_antes[0]:
                ventana.showMaximized()
            else:
                ventana.showNormal()
            boton_pantalla_completa.setText("Pantalla completa (F11)")
        else:
            maximizada_antes[0] = ventana.isMaximized()
            ventana.showFullScreen()
            boton_pantalla_completa.setText("Salir de pantalla completa (F11)")

        actualizar_disposicion()

    boton_pantalla_completa.clicked.connect(alternar_pantalla_completa)

    # Los atajos permiten ampliar la interfaz sin utilizar el ratón.
    # Ctrl+= se agrega porque en algunos teclados el signo + requiere Shift.
    atajos = []

    def agregar_atajo(combinacion, funcion):
        atajo = QShortcut(QKeySequence(combinacion), ventana)
        atajo.activated.connect(funcion)
        atajos.append(atajo)

    agregar_atajo("Ctrl++", lambda: cambiar_zoom(25))
    agregar_atajo("Ctrl+=", lambda: cambiar_zoom(25))
    agregar_atajo("Ctrl+-", lambda: cambiar_zoom(-25))
    agregar_atajo("Ctrl+0", restablecer_zoom)
    agregar_atajo("F11", alternar_pantalla_completa)

    # Esc solo sale de pantalla completa; no cierra la aplicación.
    def salir_con_escape():
        if ventana.isFullScreen():
            alternar_pantalla_completa()

    agregar_atajo("Esc", salir_con_escape)

    # Adaptarse también al maximizar o cambiar manualmente el tamaño.
    ventana.al_redimensionar = actualizar_disposicion

    # Recibir los resultados enviados por InteractionManager.
    # La interfaz no busca piezas por sí misma: espera el evento
    # resultado_consulta emitido por el gestor.
    def ver_despiece(indice):
        maquina = maquina_actual[0]
        piezas = maquina["piezas"]
        total = max(1, (len(piezas) + por_pagina - 1) // por_pagina)
        pagina_piezas[0] = min(max(indice, 0), total - 1)
        inicio = pagina_piezas[0] * por_pagina
        lista_piezas.clear()
        nombre_de_pieza.setText(
            f"Despiece · Página {pagina_piezas[0]+1} de {total} · Datos simulados"
        )
        for i, p in enumerate(piezas[inicio:inicio+por_pagina], inicio + 1):
            par = f"{p['par_apriete']} Nm" if p.get("par_apriete") is not None else "sin par"
            lista_piezas.addItem(
                f"{i}. {p['nombre']} · {p.get('referencia', 'sin referencia')} · "
                f"{par} · Stock: {p.get('repuestos', 'sin dato')}"
            )
        pagina_detalle.verticalScrollBar().setValue(0)

    def mostrar_resultado(datos):
        lista_piezas.clear()

        machine = datos["machine"]
        maquina_actual[0] = machine

        nombre_detalle.setText(
            "Máquina: " + machine["nombre"]
        )

        factor = zoom_actual[0] / 100
        ancho_disponible = max(120, pagina_detalle.viewport().width() - 50)
        colocar_imagen(
            imagen_detalle,
            machine,
            min(round(320 * factor), ancho_disponible),
            round(170 * factor)
        )

        nombre_de_pieza.setText(f"Piezas disponibles ({len(machine['piezas'])}) · Datos simulados")
        nombre_de_pieza.setWordWrap(True)
        pagina_piezas[0] = 0
        seleccion = datos.get("pieza")
        if datos.get("tarea") == "mostrar_despiece" or seleccion:
            pos = next((i for i, p in enumerate(machine["piezas"]) if p["nombre"] == seleccion), 0)
            ver_despiece(pos // por_pagina)
            if seleccion:
                lista_piezas.setCurrentRow(pos % por_pagina)
        else:
            for pieza in machine["piezas"]:
                lista_piezas.addItem(pieza["nombre"])

        # Abrir detalles solo después de recibir el resultado.
        paginas.setCurrentWidget(pagina_detalle)
        pagina_detalle.verticalScrollBar().setValue(0)
        boton_volver.setFocus()

    # Suscribir la interfaz al evento de resultados.
    bus.suscribir("resultado_consulta", mostrar_resultado)

    # Detectar la máquina elegida mediante el botón Consultar.
    def mostrar_piezas(nombre):

        lista_piezas.clear()

        # Solicitar un nuevo contexto MMI.
        teclado.solicitar_contexto()

        # Crear la interpretación EMMA con la máquina seleccionada.
        solicitud = crear_emma(
            nombre,
            "teclado",
            1.0
        )

        # Enviar la interpretación al gestor mediante EventBus.
        teclado.enviar_resultado(solicitud)

        # Actualizar el estado de la interfaz.
        estado.setText("Estado: " + gestor.state)

    voz = ModalityComponent("voz", bus)
    trabajador_voz = None
    cerrando = False

    def recibir_voz(emma):
        if trabajador_voz is None or not boton_audio.isChecked():
            return
        dato = emma["interpretation"]
        if dato.get("evento") == "despedida":
            entendido.clear()
            entendido.hide()
        elif dato["text"] and not dato.get("propuesta"):
            entendido.setText(f"Entendí «{dato['text']}» · Confianza {dato['confidence']:.0%}")
            entendido.show()
        if gestor.state == "inactivo" and not emma["interpretation"].get("evento"):
            voz.solicitar_contexto()
        voz.enviar_resultado(emma)

    def enviar_respuesta_voz(datos):
        if trabajador_voz is not None:
            trabajador_voz.respuestas.put(datos)

    def terminar_voz():
        nonlocal trabajador_voz
        voz.enviar_resultado(evento_voz("fin_audio"))
        entendido.clear()
        entendido.hide()
        trabajador_voz.deleteLater()
        trabajador_voz = None
        boton_audio.setChecked(False)
        boton_audio.setEnabled(True)
        selector_vad.setEnabled(True)
        auriculares.setEnabled(True)
        if cerrando:
            ventana.close()

    def mostrar_espectrograma(imagen):
        espectrograma.setPixmap(QPixmap.fromImage(imagen).scaled(
            min(480, max(120, ventana.width() - 40)), 85,
            Qt.IgnoreAspectRatio, Qt.SmoothTransformation,
        ))
        espectrograma.show()

    def cambiar_audio(activo):
        nonlocal trabajador_voz
        if activo and trabajador_voz is None:
            selector_vad.setEnabled(False)
            auriculares.setEnabled(False)
            trabajador_voz = VozQt(ventana, selector_vad.currentData(), auriculares.isChecked())
            trabajador_voz.espectrograma.connect(mostrar_espectrograma)
            trabajador_voz.interpretacion.connect(recibir_voz)
            trabajador_voz.mensaje.connect(estado.setText)
            trabajador_voz.error.connect(estado.setText)
            trabajador_voz.finished.connect(terminar_voz)
            estado.setText("Preparando el micrófono…")
            trabajador_voz.start()
        elif trabajador_voz is not None and not activo:
            estado.setText("Audio desactivado.")
            boton_audio.setEnabled(False)
            trabajador_voz.requestInterruption()

    def cerrar_audio():
        nonlocal cerrando
        if trabajador_voz is None:
            return True
        cerrando = True
        boton_audio.setChecked(False)
        trabajador_voz.requestInterruption()
        return False

    ventana.al_cerrar = cerrar_audio
    def navegar_por_voz(datos):
        accion = datos["accion"]
        if accion == "ampliar":
            cambiar_zoom(25)
        elif accion == "reducir":
            cambiar_zoom(-25)
        elif accion == "anterior" and pagina_piezas[0] == 0:
            paginas.setCurrentWidget(pagina_catalogo)
        elif maquina_actual[0] is not None:
            desde_catalogo = paginas.currentWidget() == pagina_catalogo
            paginas.setCurrentWidget(pagina_detalle)
            paso = 1 if accion == "siguiente" else -1
            ver_despiece(0 if desde_catalogo else pagina_piezas[0] + paso)

    for tecla, accion in (("Alt+Right", "siguiente"), ("Alt+Left", "anterior")):
        atajo = QShortcut(QKeySequence(tecla), ventana)
        atajo.activated.connect(lambda a=accion: navegar_por_voz({"accion": a}))
    bus.suscribir("navegacion_voz", navegar_por_voz)
    bus.suscribir("respuesta_voz", enviar_respuesta_voz)
    boton_audio.toggled.connect(cambiar_audio)

    diseño.addWidget(espectrograma)
    ventana.setLayout(diseño)
    aplicar_zoom()
    ventana.show()
    # El interruptor queda visible también dentro del despiece.
    if "--sin-audio" not in sys.argv:
        boton_audio.setChecked(True)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
