# Guía de uso y conversación · Asistente Paco (Hito 2)

Guía práctica para manejar el prototipo de `prototype/` hablando o con el teclado.
Todos los datos (atajos, tiempos, catálogo y respuestas) están sacados del código y de
`prototype/config.json`. Si cambias la configuración o el catálogo, cambian también aquí.

---

## 1. Cómo arrancar y activar el asistente

### 1.1 Requisitos previos

- Ollama abierto con el modelo descargado: `ollama pull qwen3:4b-instruct`.
- Micrófono conectado. Sin micrófono la app arranca igual y se maneja escribiendo.
- La primera respuesta tarda entre 20 y 30 s porque el modelo se carga en la GPU. Las
  siguientes tardan entre 3 y 6 s.

### 1.2 Comandos

| Modo | Comando (desde la raíz del repositorio) | Cuándo usarlo |
|---|---|---|
| **Altavoz** (por defecto) | `.\Abrir_Paco.bat` o `python -m prototype` | Portátil o PC con altavoces. Mientras Paco habla, el micrófono no escucha, para que no se oiga a sí mismo. Para interrumpirle: **Esc** o el botón **Parar**. |
| **Auriculares** | `.\Abrir_Paco.bat --headset` o `python -m prototype --headset` | Con casco o auriculares. El micrófono escucha siempre y **basta con hablar para cortar a Paco** (*barge-in* por voz). |
| Forzar detector de voz | `python -m prototype --vad energy` o `--vad silero` | También se puede cambiar en la propia ventana (ver 1.4). |
| Sin audio | `python -m prototype --no-audio` | Solo pantalla y teclado. |
| Consola | `python -m prototype --console` | Diálogo escrito en la terminal, sin ventana. |
| Solo comprobar | `python -m prototype --selfcheck` | Pasa las 21 autocomprobaciones y sale. |
| Pruebas | `python -m unittest` | Las 79 pruebas del repositorio. |

Antes de abrir la ventana se pasa siempre la autocomprobación. Si algo falla, la app no
arranca y dice qué ha fallado.

### 1.3 Activar la escucha

El micrófono está abierto todo el tiempo y un detector de voz (VAD) corta cada frase
automáticamente. No hace falta pulsar nada para hablar, pero cuando Paco está **en espera**
solo hace caso si la frase empieza por su nombre:

- **«Paco, …»**, **«Oye Paco, …»** u **«Hola Paco, …»** seguido de la petición, todo
  seguido: *«Paco, ¿qué par lleva el rodamiento de la cizalla?»*.
- **«Paco»** solo: contesta «Dime.» y se queda escuchando.
- **«Hola Paco»** solo: activa a Paco (si estaba en espera) y da la **bienvenida**.
  También entiende las variantes que suele escribir el reconocedor, como «ola paco»,
  «hola pako» u «hola pacos», y funciona tanto en espera como en plena conversación.
  - En voz y en un panel de la pantalla dice las **máquinas del catálogo** y las
    **6 cosas que puede hacer**. La lista de máquinas sale del catálogo, así que si se
    añade una, la menciona.
  - Ejemplo: «Hola. Las máquinas que puedes consultar son: la Cizalla, la Plegadora y el
    Puesto de Soldadura. Con ellas puedo hacer 6 cosas. Uno, consultar datos técnicos y
    stock: … Seis, cancelar o corregir: interrúmpeme cuando quieras… ¿Qué necesitas?».
  - Es larga, pero **no hace falta esperar al final**: se interrumpe con **Esc** o
    **F2**, y con auriculares (`--headset`) basta con empezar a hablar.
  - Si dices «Hola Paco» seguido de una petición («Hola Paco, ¿qué par lleva la
    cuchilla?»), no hay bienvenida: responde directamente a la petición.
- **F2** o el botón **🎤 Hablar**: activa la escucha sin decir el nombre.

Una vez activo, durante la conversación ya **no hace falta repetir «Paco»**. Vuelve a
quedar en espera en estos casos:

- **20 s** de silencio después de una respuesta.
- Tras **2 avisos** «¿Sigues ahí?» sin contestar, cuando Paco había preguntado algo y
  esperaba respuesta (el aviso salta a los 8 s).

Las frases que se oyen en espera sin «Paco» se ignoran, y la pantalla lo indica: «Ignorado
(no has dicho «Paco»)».

### 1.4 Teclado y botones

| Tecla / botón | Acción |
|---|---|
| **F2** · 🎤 Hablar | Activa la escucha. Si Paco está hablando, lo calla y te escucha |
| **F11** · ⛶ Pantalla completa | Alterna pantalla completa y ventana normal. El botón, arriba a la derecha junto a la banda de estado, cambia a «Salir de pantalla completa» |
| **Esc** · ✋ Parar / cancelar | Corta lo que esté diciendo, detiene el modelo y cancela lo pendiente |
| Campo de texto + **Enter** · Enviar | Escribir la pregunta en vez de hablar (mismo diálogo) |
| **Alt+S** / **Alt+N** (o **Enter** sobre el botón con foco) | **Sí, confirmar** / **No, cancelar** en una confirmación |
| **Tab** / **Mayús+Tab** | Recorrer los controles |
| **Ctrl+Tab** | Cambiar de pestaña: Máquinas · Despiece · Pieza · Registros |
| Lista de máquinas + **Enter** (o doble clic) | Abrir el despiece de esa máquina |
| Lista de piezas + **Enter** (o doble clic) | Abrir la ficha técnica de la pieza |
| **Ctrl +** / **Ctrl −** / **Ctrl 0** · A+ / A− | Tamaño de toda la interfaz (hasta 200 %) |
| **Selector «VAD»** | **Neuronal (Silero) · con ruido** (recomendado en el taller) o **por energía · poco ruido** (sitio silencioso). El cambio es inmediato. |

**Sobre el plano** (pestaña *Despiece*, con el foco en el plano):

| Tecla | Acción |
|---|---|
| **→** / **←** | Hoja siguiente / anterior (si el plano está sin zoom) |
| **Av Pág** / **Re Pág** | Hoja siguiente / anterior (siempre) |
| **+** / **−** / rueda del ratón | Acercar / alejar |
| **0** | Vista completa |
| Flechas (con zoom) | Desplazar la vista |
| Botones ◀ Hoja · Hoja ▶ · Zoom − · Zoom + · Vista completa | Lo mismo con el ratón |

### 1.5 Qué significa lo que se ve y se oye

**Banda de estado** (arriba). Cada estado se distingue por color, icono y texto, así que
no depende solo del color ni del sonido:

| Banda | Estado | Significado |
|---|---|---|
| ⏸ EN ESPERA (gris) | `inactivo` | Solo atiende a «Paco» o a F2 |
| 🎤 ESCUCHANDO (azul) | `escuchando` | Puedes hablar sin decir «Paco» |
| … PENSANDO (ámbar) | `procesando` | Está transcribiendo o consultando al modelo |
| ? ¿CONFIRMAS? (morado) | `confirmando` | Espera un sí o un no. Aparece un cuadro con la acción y sus datos |
| ⚙ EJECUTANDO (verde) | `ejecutando` | Está haciendo la acción |
| ✗ ERROR (rojo) | `error` | Ha fallado algo; vuelve a espera |

Además:

- **Destellos**: «✓ HECHO» en verde cuando una acción sale bien y «✗ NO ENTENDIDO / ERROR»
  en rojo cuando no.
- Debajo de la banda se ven:
  - lo que ha entendido el reconocedor (🎤) con su **barra de confianza**;
  - la **respuesta de Paco** escrita;
  - una línea de avisos («⏳ ¿Sigues ahí?», la ayuda tras no entender, el estado del
    micrófono);
  - el **espectrograma** en vivo del micrófono.

**Los 4 earcons** (sonidos cortos, distintos en forma y timbre, no solo en tono):

| Earcon | Cómo suena | Cuándo suena |
|---|---|---|
| `escuchando` | Subida corta (160 ms) | Paco se activa («Paco» o F2) |
| `procesando` | Pulso suave (60 ms) | Ha recibido tu frase y se pone a pensar |
| `confirmado` | Dos notas ascendentes (210 ms) | Una acción ha salido bien: dato consultado, despiece abierto, **cambio de hoja**, zoom, registro guardado, o un «no» aceptado |
| `error` | Bajada grave y áspera (270 ms) | No te ha entendido, falta un dato, lo pedido no está en el catálogo o ha fallado algo |

---

## 2. Catálogo real cargado

Fuente: `prototype/data/catalog.json`. Los datos son **simulados** para el prototipo. Paco
solo responde sobre lo que aparece aquí. Si le preguntas por algo que no existe (un torno,
por ejemplo), dice que no lo tiene y enumera lo que sí hay.

### Cizalla · CZ-3000 hidráulica · 2 hojas

Hoja 1: *Grupo de corte*. Hoja 2: *Transmisión y tope*.
También la entiende como: cizaya, sizalla, cisalla, guillotina, cisaille.

| Hoja | N.º | Pieza | Referencia | Par (N·m) | Stock | También vale decir |
|---|---|---|---|---|---|---|
| 1 | 1 | Cuchilla | CUC-3000-HSS | 30 | 2 | hoja de corte, cuchiya, lame |
| 1 | 2 | Pisador | PIS-CZ-08 | 28 | 6 | prensachapa, presseur |
| 1 | 3 | Guía lateral | GUI-CZ-12 | 18 | 3 | guía, escuadra, guide |
| 2 | 1 | Rodamiento | ROD-6205-2RS | 45 | 4 | cojinete, rulemán, roulement |
| 2 | 2 | Tope trasero | TOP-CZ-750 | 24 | 1 | tope, tope de atrás, butée |
| 2 | 3 | Correa | COR-SPA-1250 | 12 | 5 | correa de transmisión, courroie |
| 2 | 4 | Polea | POL-SPA-200 | 35 | **0** | poulie |
| 2 | 5 | Sensor de tope | SEN-IND-M12 | 4 | 3 | final de carrera, capteur |

### Plegadora · PL-125 sincronizada · 2 hojas

Hoja 1: *Herramienta y bancada*. Hoja 2: *Grupo hidráulico*.
También la entiende como: plegadera, pliegadora, prensa plegadora, plegadura, plieuse.

| Hoja | N.º | Pieza | Referencia | Par (N·m) | Stock | También vale decir |
|---|---|---|---|---|---|---|
| 1 | 1 | Punzón | PUN-88-R08 | 38 | 4 | punsón, poinçon |
| 1 | 2 | Matriz | MAT-V16-88 | 40 | 2 | matris, matrice |
| 1 | 3 | Sensor de posición | SEN-LIN-500 | 5 | **0** | regla, encóder |
| 1 | 4 | Pedal de mando | PED-3P-SEG | 9 | 3 | pedal, pédale |
| 2 | 1 | Cilindro hidráulico | CIL-PL-125-Y1 | 55 | 1 | cilindro, pistón, vérin |
| 2 | 2 | Válvula proporcional | VAL-PROP-NG6 | 14 | 2 | válvula, electroválvula, vanne |
| 2 | 3 | Bomba hidráulica | BOM-ENG-16 | 26 | 1 | bomba, pompe |
| 2 | 4 | Filtro de aceite | FIL-HID-10 | 10 | 8 | filtro, filtre |

### Puesto de Soldadura · MIG-MAG 350 A · 1 hoja

Hoja 1: *Equipo y antorcha*.
También lo entiende como: soldadura, soldador, la soldadora, puesto de soldar, poste de soudure.

| Hoja | N.º | Pieza | Referencia | Par (N·m) | Stock | También vale decir |
|---|---|---|---|---|---|---|
| 1 | 1 | Antorcha | ANT-MB36 | 6 | 2 | pistola, torcha, torche |
| 1 | 2 | Boquilla | BOQ-16-CON | 2 | 15 | tobera, buse |
| 1 | 3 | Tubo de contacto | TUB-M6-10 | 3 | 40 | punta de contacto, tube contact |
| 1 | 4 | Rodillo de arrastre | ROA-V-10 | 8 | 4 | rodillo, galet |
| 1 | 5 | Manorreductor | MAN-AR-CO2 | 20 | 1 | manómetro, regulador de gas, détendeur |
| 1 | 6 | Pinza de masa | PIN-500A | 10 | 3 | masa, pince de masse |

Cada pieza tiene además un **procedimiento** de mantenimiento, que aparece en la ficha
(pestaña *Pieza*).

---

## 3. Qué puedes hacer y cómo pedirlo

No hay frases fijas: un modelo de lenguaje local interpreta lo que dices. Los ejemplos son
solo orientativos y se puede decir de muchas otras formas. Paco recuerda la **máquina, la
pieza y la hoja activas**, así que no hace falta repetirlas.

**Regla de confianza.** Se aplica a todo lo que dices por voz:

- Si el reconocedor está poco seguro (por debajo del **45 %**), Paco pide que lo repitas.
- Entre el **45 %** y el **80 %**, antes de actuar pregunta «¿Quieres…?».
- Por encima del **80 %**, lo hace directamente y lo confirma con pantalla y earcon.

### 3.1 Consultar datos técnicos y stock (T1)

| Tú dices | Paco responde | En pantalla |
|---|---|---|
| «Paco, ¿qué par lleva el rodamiento de la cizalla?» | «El par de apriete del rodamiento es de 45 newton metro.» | Pestaña **Pieza**: ficha completa (referencia, par, stock, plano, procedimiento) |
| «¿Y hay repuesto?» | «Hay 4 unidades de rodamiento en almacén.» | Ficha actualizada |
| «¿Qué referencia tiene?» | «La referencia del rodamiento es R O D, 6205, 2 R S.» (la deletrea para que se entienda) | Ficha |
| «¿Cómo se cambia?» / «Dime el procedimiento» | Lee el procedimiento de esa pieza | Ficha con el procedimiento |
| «¿Quedan poleas?» | «No queda ningún repuesto de polea en almacén.» | Ficha de la Polea |
| «Quiero consultar la plegadora» / «¿Qué piezas lleva?» | «La Plegadora tiene 8 piezas: punzón, matriz, … Su despiece tiene 2 hojas. ¿Qué necesitas?» | Pestaña **Máquinas** con la Plegadora seleccionada y sus piezas |
| «¿Y el cilindro?» (seguido de lo anterior) | Te pregunta qué dato quieres o te da la ficha | Ficha del Cilindro hidráulico |

Si falta un dato, Paco lo pregunta en pocas palabras («¿Qué pieza de la Plegadora?») y
continúa cuando lo das.

**Variantes de pronunciación** (perfil de Mohammed). Se entienden expresiones como
«el roulement de la cisaille», «la lame de la sizalla» o «el vérin de la plegadera», y se
resuelven a los nombres del catálogo. Además, el reconocedor corrige palabras que suenan
parecido a las del catálogo.

### 3.2 Abrir despieces y navegar por el plano (T2 + T3)

| Tú dices | Qué pasa |
|---|---|
| «Enséñame el despiece de la cizalla» | Pestaña **Despiece**, hoja 1. Dice «Aquí tienes el despiece de la Cizalla, hoja 1: grupo de corte.» y suena `confirmado` |
| «Pasa a la siguiente» / «La siguiente hoja» | Hoja 2, «Hoja 2.» y earcon (también **→**, **Av Pág** o el gesto de deslizar) |
| «Vuelve atrás» / «La anterior» | Hoja anterior |
| «Acércalo» / «Más grande» | Zoom +, «Ampliado.» |
| «Aléjalo» / «Más pequeño» | Zoom −, «Reducido.» |
| «Vista completa» / «Como estaba» | Zoom 100 %, «Vista completa.» |
| «Muévelo a la derecha» / «Baja un poco» | Desplaza la vista |
| «Señálame la cuchilla» / «Marca el número tres» | Abre la hoja de esa pieza y **resalta su globo en rojo** (relleno rojo y número blanco, más grande). Dice «Número 3: guía lateral. Referencia …» |

La línea bajo el plano indica siempre la máquina, la hoja (por ejemplo 2/2), el título, el
zoom y la pieza resaltada. Si estás en la última hoja y pides la siguiente: «Ya estás en la
última hoja.»

### 3.3 Registrar una incidencia paso a paso (T4)

**Si no sabes qué decir**, pide solo la intención: «Quiero registrar una incidencia»,
«Quiero abrir una avería» o «Quiero registrar una incidencia en la plegadora». Paco no
guarda ni propone nada todavía: te explica qué necesita, en voz y en un panel con los
pasos.

- Sin máquina: «Para registrar una incidencia, dime qué máquina es, qué pieza está
  afectada y qué fallo tiene. Por ejemplo: registra el rodamiento de la Cizalla como
  desgastado con gravedad alta. Después te pediré confirmación antes de guardarla.»
- Con máquina (dicha o ya activa): la selecciona en pantalla y solo pide la pieza, por
  su nombre o su número en el plano, y el fallo con su gravedad.

Después basta con ir dando los datos, aunque sea en varios turnos:

| Tú | Paco |
|---|---|
| «Quiero registrar una incidencia» | Te explica los pasos, como arriba |
| «El punzón de la plegadora está mellado» | «¿Qué gravedad le pongo: baja, media o alta?» |
| «Media» | Marca el punzón en rojo, muestra el cuadro de confirmación y pregunta «¿Lo confirmo?» |
| «Sí» | «Incidencia registrada con el número 1.» |

Si lo dices todo de una vez, va directo a la confirmación:

1. **Dicta la incidencia** con la pieza y lo que le pasa. Puedes referirte a ella por su
   nombre, por su número del plano, o como «esta» si ya está activa:
   *«Registra el rodamiento como desgastado, gravedad media.»*
2. **Paco marca la pieza en rojo** en su hoja del despiece y abre el cuadro
   **«ACCIÓN IRREVERSIBLE»** con los datos:
   ```
   Máquina: Cizalla
   Pieza: Rodamiento (hoja 2, n.º 1)
   Gravedad: media
   Descripción: Rodamiento desgastado
   ```
   Lo dice en voz alta: «Voy a registrar una incidencia de gravedad media en el rodamiento
   de la Cizalla: rodamiento desgastado. ¿Lo confirmo?». La banda se pone en ¿CONFIRMAS?.
3. **Responde**:
   - **Para guardar** hace falta un sí claro: «sí», «vale», «confirmo», «adelante», «oui»,
     **Alt+S** o el pulgar arriba. Respuesta: «Incidencia registrada con el número 1.» y
     se ve en la pestaña **Registros**.
   - **Para no guardar**: «no», «espera», «déjalo», **Alt+N** o **Esc**. Respuesta:
     «Vale, no lo hago.»
   - **Para corregir**: «No, gravedad alta». Paco vuelve a proponerla con el dato nuevo y
     pide confirmar otra vez.
4. Si falta la gravedad, la pregunta: «¿Qué gravedad le pongo: baja, media o alta?».
   Entiende «urgente» o «parada» como alta, «leve» como baja y «no es urgente» como media.

> **Paco no se inventa datos.** Si el modelo de lenguaje rellena por su cuenta la
> descripción, la gravedad, el trabajo o los minutos, el InteractionManager lo detecta,
> no propone el registro y te pregunta el dato («¿Qué trabajo has hecho?»).
>
> **Blindaje.** Ni una confianza del 100 % ni el modelo de lenguaje pueden guardar sin tu
> sí. La comprobación está en el código del InteractionManager y además la base de datos
> exige un token de confirmación de un solo uso. Respuestas ambiguas como «alta» o «la del
> punzón» no cuentan como sí: Paco contesta «Necesito un sí claro para guardarlo».

### 3.4 Dictar y guardar un parte de trabajo (T5)

**Si no sabes qué decir**: «Quiero registrar un parte de trabajo» o «Quiero registrar un
parte de la cizalla». Paco te explica qué necesita y no guarda nada todavía. Si nombras
la máquina, queda seleccionada.

- Sin máquina: «Para registrar el parte de trabajo, dime qué máquina has reparado, qué
  trabajo has hecho y cuántos minutos te ha llevado. Por ejemplo: cambio de rodamiento en
  la Cizalla, cuarenta minutos. Te mostraré los campos en pantalla para que los confirmes
  antes de guardar.»
- Con máquina: «Vale, un parte de la Cizalla. Dime qué trabajo has hecho y cuántos
  minutos te ha llevado…». Luego respondes, por ejemplo, «cambio de correa, veinte
  minutos».

1. **Dicta máquina, trabajo y minutos**, todo de una vez o por partes:
   *«Registra el parte: cambio de rodamiento en la cizalla, cuarenta minutos.»*
2. Si falta algo lo pide: «¿Cuántos minutos te ha llevado?» o «¿Qué trabajo has hecho?».
3. **Revisa en pantalla** el cuadro de confirmación:
   ```
   Máquina: Cizalla
   Acción realizada: cambio de rodamiento
   Tiempo: 40 min
   ```
   Paco dice: «Voy a guardar un parte de la Cizalla: cambio de rodamiento, 40 minutos.
   ¿Lo confirmo?». Acepta «media hora» (30 min) o «una hora» (60 min).
   Las observaciones solo aparecen si tú las has dicho.
4. **Confirma** («confirmado», «sí», **Alt+S**) y Paco contesta «Parte de trabajo
   guardado con el número 1.». Lo puedes ver en **Registros**.
   **Corrige** («no, fueron cincuenta minutos») y Paco lo vuelve a proponer.
   **Descarta** («no», **Esc**).

### 3.5 Interrumpir y corregir (T6)

| Situación | Cómo | Qué pasa |
|---|---|---|
| Paco está hablando (también la bienvenida) y ya tienes lo que necesitas | **Esc**, **Parar** o **F2**. Con `--headset`, basta con **empezar a hablar** | Se calla al momento, se vacía la cola de voz y se detiene el modelo. Vuelve a ESCUCHANDO |
| Ha entendido mal la pieza o la máquina | «No, esa no, la cuchilla» | Repite la acción con el dato corregido |
| Hay una confirmación pendiente y cambias de idea | «Déjalo» / «Cancela» / **Esc** | «Cancelado.» No se guarda nada |
| Quieres otra cosa a mitad de respuesta | Dila directamente | La respuesta anterior se abandona y se atiende la nueva |

**Lo que se conserva y lo que no.** Tras una interrupción, Paco **mantiene el contexto**:
máquina, pieza y hoja activas. En su memoria de la conversación guarda **solo las frases
que llegaste a oír**, no las que cortaste.

### 3.6 Si no te entiende o no contestas

- **No te entiende** (ruido o baja confianza):
  - La primera vez dice «Perdona, no te he entendido. ¿Puedes repetirlo?».
  - La segunda te recuerda lo que puedes pedir: «Puedes pedirme un dato o el stock de una
    pieza, un despiece, o registrar una incidencia o un parte.».
  - La ayuda completa se ve siempre en la línea de avisos (ℹ).
  - Al **tercer** fallo lo deja: «No consigo entenderte…» y vuelve a espera.
- **No contestas** cuando Paco ha preguntado algo:
  - A los 8 s muestra «⏳ ¿Sigues ahí?» y lo dice, repitiendo la pregunta.
  - Al segundo silencio dice «No te oigo. Lo dejo aquí…», descarta lo pendiente sin
    guardar nada y vuelve a EN ESPERA.

---

## 4. Guion de prueba rápida de extremo a extremo (unos 3 minutos)

Arranca con `.\Abrir_Paco.bat`, espera a que la banda diga EN ESPERA y lanza una pregunta
de calentamiento (la primera tarda unos 20 s). Luego sigue estos turnos en orden:

| # | Tú dices / haces | Qué debes ver y oír | Qué se comprueba |
|---|---|---|---|
| 0 | «Hola Paco» y, cuando vaya por «Uno, consultar datos técnicos…», pulsa **F2** | Earcon de activación, panel de bienvenida con las 3 máquinas y las 6 funciones; al pulsar F2 se calla | Saludo dinámico e interrupción de la bienvenida |
| 1 | «Paco, ¿qué par de apriete lleva el rodamiento de la sizalla?» | Earcons de activación y de proceso. «El par de apriete del rodamiento es de 45 newton metro.» Ficha en la pestaña **Pieza** | Palabra de activación, tolerancia fonética («sizalla»), T1 |
| 2 | «¿Y hay repuesto?» | «Hay 4 unidades de rodamiento en almacén.» | Memoria de contexto |
| 3 | «Enséñame el despiece de la plegadora» → luego «pasa a la siguiente» (o **→**) → «acércalo» | Plano de la Plegadora, hoja 1; después hoja 2/2 con earcon; después zoom al 125 % | Cambio de contexto, T2, T3 |
| 4 | «Registra el cilindro como que pierde aceite, es urgente» | **Globo n.º 1 en rojo** en la hoja 2. Cuadro ACCIÓN IRREVERSIBLE con Máquina Plegadora, Pieza Cilindro hidráulico (hoja 2, n.º 1), Gravedad alta. «¿Lo confirmo?» | T4 y confirmación obligatoria |
| 5 | Di «alta», y después «sí» | Con «alta»: «Necesito un sí claro para guardarlo…». Con «sí»: «Incidencia registrada con el número N.» y entrada en **Registros** | Blindaje de irreversibles |
| 6 | «Quiero consultar la cizalla» y, mientras enumera las piezas, pulsa **Esc** (o, con `--headset`, di «para») | Se calla al instante, dice «Cancelado.» y la banda vuelve a ESCUCHANDO. Después «¿y la cuchilla?» responde sobre la cuchilla de la Cizalla | T6: *barge-in* con el contexto intacto |

Opcional, si sobra tiempo:

- «Quiero registrar un parte de la cizalla» y después «cambio de correa, veinte minutos»
  (guía paso a paso y campos en pantalla).
- **F11** para pantalla completa, y Ctrl + para subir la interfaz al 200 %.
- Calla 8 s tras una pregunta de Paco para ver el aviso «⏳ ¿Sigues ahí?».
- Cambia el selector VAD a «por energía · poco ruido» y repite el turno 1.
