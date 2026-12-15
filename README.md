# Asistente multimodal — Aceros Paco S.L. (Hito 2: diálogo por voz)

Asistente de taller por voz, 100 % local: el operario pregunta con naturalidad
(«oye Paco, ¿qué par lleva el rodamiento de la cizalla?», «¿y hay repuesto?»,
«regístrala como desgastada») y Paco responde hablando y en pantalla.

- **Arquitectura W3C MMI**: componentes de modalidad (voz, GUI, gestos en el Hito 3)
  que solo hablan con el `InteractionManager` por un bus de eventos con EMMA en JSON.
- **Diálogo con LLM + *tool calling***: 9 herramientas del dominio con parámetros
  cerrados (`enum`). Sin listas de frases fijas.
- **Seguridad en código**: las acciones irreversibles (incidencias, partes) nunca se
  ejecutan sin una confirmación explícita, aunque el LLM o la confianza digan otra cosa.
- **Pipeline de voz en hilos**: captura a 16 kHz → MFCC/espectrograma → SileroVAD o
  EnergyVAD → faster-whisper → LLM en *streaming* → Piper frase a frase → altavoz,
  con *barge-in*.
- **Accesibilidad WCAG 2.2** en PySide6, pensada para operarios con pérdida auditiva.

**¿Cómo se usa y qué se le puede decir?** Consulta la [guía de uso y conversación](GUIA_USO_VOZ.md):
arranque, atajos, earcons, catálogo real, ejemplos de cada tarea y un guion de prueba de 3 minutos.

El código del Hito 2 vive en el paquete [`prototype/`](prototype/). La carpeta
`principal/` contiene el código anterior (Hito 1 y primeros pasos del Hito 2). Se
conserva como referencia, pero **ya no es el punto de entrada**.

---

## 1. Requisitos

| | |
|---|---|
| SO | Windows 10/11 (probado), Linux o macOS |
| Python | **3.12** (faster-whisper/ctranslate2 y piper-tts publican wheels para 3.12) |
| Ollama | ≥ 0.4 con un modelo que admita *tools* (por defecto `qwen3:4b-instruct`) |
| Audio | micrófono; auriculares o casco si quieres *barge-in* por voz |
| Disco | ~3 GB (LLM 2,5 GB + Whisper base 150 MB + voz Piper 63 MB) |

Todo funciona **sin conexión** una vez descargados los modelos.

## 2. Instalación desde cero

Ejecuta los comandos desde la carpeta raíz del repositorio (la que contiene `prototype/`).

### Opción A: `venv` + `pip` (PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Opción B: `uv`

```powershell
uv venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt
```

En Linux/macOS, activa con `source .venv/bin/activate`.

### Modelo de lenguaje (Ollama)

1. Instala Ollama desde <https://ollama.com/download>.
2. Descarga el modelo y comprueba que el servicio responde:

```powershell
ollama pull qwen3:4b-instruct
ollama list
```

El prototipo se conecta a `http://127.0.0.1:11434` (configurable).

### Voz de Piper (español)

Descarga los dos ficheros de la voz `es_ES-davefx-medium` en `data/voices/`:

```powershell
New-Item -ItemType Directory -Force data\voices
$base = "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium"
Invoke-WebRequest "$base/es_ES-davefx-medium.onnx"      -OutFile data\voices\es_ES-davefx-medium.onnx
Invoke-WebRequest "$base/es_ES-davefx-medium.onnx.json" -OutFile data\voices\es_ES-davefx-medium.onnx.json
```

Puedes usar otra voz si cambias `paths.piper_voice` en `prototype/config.json`.

### Modelo Whisper

La primera ejecución descarga `Systran/faster-whisper-base` (~150 MB) en la caché de
HuggingFace. Después se carga desde la caché sin red. Para precargarlo con conexión:

```powershell
python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8')"
```

## 3. Ejecución

```powershell
python -m prototype                 # autocomprobación + interfaz con voz
python -m prototype --selfcheck     # solo la autocomprobación
python -m prototype --headset       # auriculares: barge-in por voz (full duplex)
python -m prototype --vad energy    # forzar EnergyVAD en lugar de Silero
python -m prototype --no-audio      # interfaz sin micrófono ni altavoz (teclado)
python -m prototype --console       # diálogo por teclado en la terminal
python -m unittest test.test_prototype -v
```

`python -m prototype` ejecuta siempre la autocomprobación. Si falla alguna
comprobación obligatoria, la interfaz no arranca. Los modelos o dispositivos que
falten solo generan **avisos**, y la aplicación se degrada en lugar de romperse.
Por ejemplo, sin Piper las respuestas salen solo en pantalla, y sin Whisper se usa
el teclado.

### Cómo se usa

- Di **«Paco»** seguido de la petición («Paco, enséñame el despiece de la plegadora»),
  o pulsa **Hablar (F2)**. Durante la conversación no hace falta repetir «Paco».
  Tras 20 s sin hablar, el asistente vuelve a espera.
- Ejemplos: «¿qué par de apriete lleva el rodamiento de la cizalla?» · «¿y hay repuesto?» ·
  «regístrala como desgastada» · «pasa a la siguiente hoja» · «acércalo» ·
  «selecciona el número tres» · «cuántos roulement quedan en la cisaille» ·
  «apunta un parte: he cambiado la cuchilla de la cizalla, cuarenta minutos».
- Confirmar: «sí», «vale», «dale», «oui», o el botón **Sí (Enter)**. Rechazar: «no»,
  «espera», «déjalo», o **No / Esc**. **Esc** también corta la voz en el acto.
- Teclado: Tab/Mayús+Tab recorren todo, las flechas mueven listas y plano, Enter
  activa, Av Pág/Re Pág cambian de hoja, +/− hacen zoom y **Ctrl+más/menos/0**
  cambian el tamaño de la interfaz hasta el 200 %.

Los datos técnicos del catálogo son **simulados**. No los uses como referencia real.

## 4. Configuración ([`prototype/config.json`](prototype/config.json))

Todos los umbrales, modelos, tiempos de espera y rutas están en ese fichero.
Para pruebas puntuales puedes sobrescribir cualquier clave con una variable de
entorno `PACO__SECCION__CLAVE`, por ejemplo `$env:PACO__VAD__BACKEND = "energy"`.

| Clave | Por defecto | Qué hace |
|---|---|---|
| `confidence.c_min` / `c_max` | 0.45 / 0.80 | Política de confianza (§5) |
| `dialogue.max_nomatch` / `max_noinput` | 3 / 2 | Reintentos antes de abandonar |
| `dialogue.noinput_timeout_s` | 8 | Espera de respuesta tras una pregunta |
| `dialogue.wake_word` | `paco` (difuso) | Activación por nombre |
| `llm.backend` | `ollama` | `ollama` u `openai` (API compatible) |
| `llm.ollama.model` / `num_ctx` | `qwen3:4b-instruct` / 3072 | Modelo local |
| `llm.openai.api_key_env` | `OPENAI_API_KEY` | **Nombre** de la variable con la clave |
| `vad.backend` | `silero` | `silero` o `energy` |
| `vad.end_silence_ms` | 450 | Silencio que cierra una frase |
| `audio.anti_echo_mode` | `mute_vad_on_tts` | `mute_vad_on_tts` o `headset_full_duplex` |
| `asr.model` | `base` | Modelo faster-whisper (`tiny`, `base`, `small`…) |

**API compatible con OpenAI (opcional):** pon `"backend": "openai"`, ajusta
`base_url` y `model`, y define la clave **en el entorno** con
`$env:OPENAI_API_KEY = "…"`. Si la variable no existe, el prototipo vuelve a Ollama
local. El código fuente no contiene ninguna clave, y la autocomprobación lo verifica.

## 5. Política de confianza y seguridad

Sea `c` la confianza EMMA de la entrada (media de `exp(avg_logprob)` de los
segmentos de Whisper; 1,0 para teclado y botones):

| Caso | Comportamiento |
|---|---|
| `c < c_min` | *nomatch*: no se consulta al LLM ni se ejecuta nada; se pide repetir por voz y en pantalla |
| `c_min ≤ c < c_max` | estado `confirmando` con pregunta explícita («¿Quieres el par de apriete del rodamiento de la Cizalla?») |
| `c ≥ c_max` | confirmación implícita y eco multimodal: se actualiza la pantalla y suena el earcon «confirmado» |
| Herramienta `irreversible=True` | **siempre** `confirmando`, con cualquier `c` y venga de voz, teclado, botón o gesto |

Las acciones irreversibles están blindadas en código con varias capas
independientes, no solo en el prompt:

1. `InteractionManager._dispatch_tool` envía toda herramienta irreversible a `confirmando`.
2. `InteractionManager._execute` bloquea y registra cualquier ejecución irreversible sin token.
3. Un «sí» que llega por voz o teclado solo vale si la frase contiene una afirmación
   explícita. Si el LLM interpreta «alta» como un sí, Paco vuelve a preguntar.
4. `DataComponent` exige un `ConfirmationToken` de un solo uso, ligado a la herramienta
   y a sus argumentos exactos y con caducidad, para escribir en SQLite.
5. Anclaje anti-invención: si el LLM propone una máquina o pieza que el usuario no ha
   dicho y que no está en el contexto (p. ej. «husillo del torno» → *Punzón de la
   Plegadora*), se rechaza.

## 6. Arquitectura

```text
               ┌──────────────── EventBus (eventos MMI, EMMA en JSON) ────────────────┐
               │                                                                       │
 SpeechModalityComponent         InteractionManager (actor + FSM transitions)          GUIModalityComponent
 captura→DSP→VAD→Whisper ──Done──▶ política c_min/c_max, irreversibles,     ──render──▶ PySide6 (solo vista)
 Piper◀──speak/earcon────────────  noinput/nomatch, contexto, historial     ◀──EMMA──── teclado / botones
 barge-in ──CancelRequest───────▶  LLM (Ollama/OpenAI) + ToolExecutor                   GestureModalityComponent
                                          │                                               (interfaz H3 lista)
                                    DataComponent (catálogo, planos, SQLite + tokens)
```

| Fichero | Responsabilidad |
|---|---|
| `prototype/__main__.py` | Entrada `python -m prototype`, opciones y autocomprobación |
| `prototype/config.json`, `config.py` | Configuración única y su validación |
| `prototype/mmi/` | `EventBus`, eventos MMI, EMMA (`make_emma`/`validate_emma`) y `ModalityComponent` |
| `prototype/interaction_manager.py` | FSM `inactivo/escuchando/procesando/confirmando/ejecutando/error`, política, diálogo |
| `prototype/tools.py` | 9 herramientas (esquemas con `enum`), validación, ejecución y frases habladas |
| `prototype/context.py` | Memoria de contexto en JSON, externa al LLM e inyectada en cada turno |
| `prototype/data_component.py` | Catálogo, resolución difusa (alias, francés), persistencia con tokens |
| `prototype/llm.py` | Backends con *streaming* y cancelación por socket; `SentenceSplitter` |
| `prototype/prompts/system_prompt.txt` | Prompt de sistema (personalidad, ruido y acentos, catálogo) |
| `prototype/speech/` | `component.py` (hilos), `vad.py` (Energy/Silero + segmentador), `asr.py`, `tts.py`, `dsp.py`, `earcons.py` |
| `prototype/gui/` | Ventana, espectrograma, visor de planos y tema con contrastes verificados |
| `prototype/gesture.py` | `GestureModalityComponent` para el Hito 3 |
| `prototype/telemetry.py` | Marcas de latencia → `logs/latency_metrics.jsonl` |
| `prototype/data/catalog.json`, `assets/` | 3 máquinas, 22 piezas, 5 planos SVG y 4 earcons |

**Herramientas:** `consultar_maquina`, `consultar_dato_tecnico`, `consultar_stock`, `mostrar_despiece`,
`navegar_vista`, `seleccionar_pieza`, `registrar_incidencia` (irreversible),
`registrar_parte_trabajo` (irreversible) y `cancelar_accion_actual`. La herramienta
interna `responder_confirmacion` solo se ofrece al LLM cuando hay algo pendiente.

**Respuesta hablada:** tras una herramienta, Paco dice una frase generada a partir
del dato del catálogo, sin una segunda llamada al LLM. Es más rápido y el LLM no
puede alterar el dato. El texto libre del LLM (aclaraciones, preguntas) se envía a
Piper frase a frase mientras se genera.

**Barge-in:** si el usuario habla mientras Paco habla o piensa (260 ms de voz), el
componente de voz corta el audio y vacía la cola de Piper. Después emite
`CancelRequest`, y el IM aborta la generación del LLM cerrando el socket. En el
historial queda solo el texto de las frases que llegaron a sonar completas.

**Control de eco:** con `mute_vad_on_tts` (altavoz), el VAD no escucha mientras
suena Paco ni durante los 250 ms siguientes. Se puede interrumpir con Esc, o por voz
mientras el LLM piensa. Con `headset_full_duplex` (auriculares o casco), el VAD
escucha siempre y la voz del usuario corta la respuesta.

## 7. Telemetría y evaluación

Cada turno de voz añade una línea a `logs/latency_metrics.jsonl` con estas marcas
(`time.perf_counter`): `t_speech_end`, `t_asr_done`, `t_llm_first_token`,
`t_tts_first_chunk` y `t_first_audio_out`. También guarda la decisión tomada y la
herramienta usada.

```powershell
python scripts/analyze_latency.py --by decision       # media/p50/p95 por etapa + logs/latency_hist.png
python scripts/eval_vad.py --speech "data/voz/*.wav" --noise data/ruido_nave.wav --snr 10 0
python scripts/eval_asr_wer.py --principal-corpus     # WER (jiwer), entidades y c_min/c_max propuestos
python scripts/eval_asr_wer.py --manifest corpus.csv --apply
python scripts/generate_blueprints.py                 # regenerar planos SVG y earcons WAV
```

- `eval_vad.py` usa el mismo segmentador que la aplicación. Mide falsos positivos por
  minuto, omisiones, precisión del fin de voz, latencia añadida y CPU por bloque. Sin
  `--noise`, genera ruido de taller sintético (zumbido, ruido marrón y golpes).
  Acepta un manifiesto con `start_s`/`end_s` anotados para tener una referencia exacta.
- `eval_asr_wer.py` acepta un manifiesto CSV (`audio,reference,condition`) o el corpus
  grabado con `python -m principal.corpus_voz` (`data/corpus/P?/ambiente/NN.wav`).
  Propone el par `c_min`/`c_max` de menor coste con error aceptado ≤ 2 %, y solo lo
  guarda si pasas `--apply`.

### Latencias medidas en el equipo de desarrollo

Equipo: GTX 1650 de 4 GB, Whisper base int8 en CPU y `qwen3:4b-instruct`.

| Etapa | Medido |
|---|---|
| VAD: fin de voz → cierre del segmento | ~430–460 ms (incluye `end_silence_ms` = 450) |
| Whisper base (frase corta, CPU) | ~0,7–1,4 s |
| Confirmación «sí»/«no» (vía rápida, sin LLM) | < 20 ms |
| LLM hasta la *tool call* (en caliente) | ~3–6 s; en frío ~20–30 s, que cubre el precalentamiento |

**El objetivo de 800 ms no se alcanza con este hardware.** El cuello de botella es
la generación del LLM: el modelo 4B no cabe entero en 4 GB de VRAM y genera unos
14 tokens/s, y una *tool call* son unos 35–45 tokens. Para acercarse al objetivo:
usar un modelo más pequeño (`ollama pull qwen3:1.7b` y cambiar
`llm.ollama.model`), una GPU con ≥ 6 GB, o un backend OpenAI compatible. Mide el
resultado con `analyze_latency.py`.

## 8. Accesibilidad (WCAG 2.2)

- Navegación completa por teclado y sin trampas de foco. La autocomprobación
  recorre la ventana con Tab.
- Contraste mínimo de 5,5:1 en todas las parejas texto/fondo, incluidas las de cada
  estado. Se calcula con la fórmula WCAG en la autocomprobación.
- Controles de 32 px como mínimo (WCAG pide 24 px), que escalan con el zoom de interfaz.
- Zoom de interfaz hasta el 200 %. El contenido está dentro de un área desplazable y
  pasa a una sola columna cuando no cabe.
- `setAccessibleName`/`setAccessibleDescription` en todos los controles interactivos.
- Estado siempre visible con color, símbolo y texto («🎤 ESCUCHANDO», «? ¿CONFIRMAS?»,
  «✓ HECHO», «✗ ERROR»). La transcripción, la confianza y la respuesta se muestran
  siempre por escrito, para no depender del audio en entornos de 85–120 dB.

## 9. Pruebas

```powershell
python -m prototype --selfcheck          # 21 comprobaciones obligatorias + informe de entorno
python -m unittest test.test_prototype -v
python -m unittest                       # toda la suite (prototype/ y principal/): 79 pruebas
```

Las comprobaciones usan un LLM programado, sin red y deterministas. Cubren el ciclo
`NewContextRequest → StartRequest → DoneNotification`, EMMA, la FSM, la política
de confianza, el blindaje de irreversibles, noinput/nomatch, la memoria de contexto,
el *streaming* por frases, el *barge-in*, la reparación del historial, VAD, ASR,
earcons, telemetría, herramientas, planos, GUI con accesibilidad y la interfaz de gestos.

Las pruebas antiguas de `test/` (`test_voz.py`, `pruebas.py`…) prueban `principal/`.
