
# Asistente multimodal — Aceros Paco S.L.

## Descripción

Prototipo de asistente multimodal desarrollado en Python para
consultar máquinas y piezas de un taller industrial.

El proyecto integra una interfaz gráfica, gestión de estados,
reconocimiento de voz, síntesis de voz e inteligencia artificial local.

## Tecnologías

- Python 3.12
- PySide6: interfaz gráfica
- transitions: máquina de estados
- JSON: catálogo de máquinas
- EventBus: comunicación entre componentes
- EMMA: representación de interpretaciones multimodales
- sounddevice: captura de audio
- Silero VAD: detección de actividad de voz
- faster-whisper: reconocimiento de voz
- Piper TTS: generación de respuestas habladas
- Ollama y Qwen3: procesamiento de consultas mediante IA local

## Requisitos previos

- Windows
- Python 3.12
- Git
- Micrófono para utilizar las funciones de voz
- Ollama instalado y ejecutándose para las funciones con IA

## Instalación

Desde la carpeta principal del proyecto, crear el entorno virtual:

```powershell
py -3.12 -m venv .venv312
```

Instalar las dependencias:

```powershell
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
```

### Configuración de Ollama

Instalar Ollama desde https://ollama.com/download

Descargar el modelo utilizado por el proyecto:

```powershell
ollama pull qwen3:4b-instruct
```

Ollama debe estar ejecutándose para responder consultas con el modelo.

### Configuración de Piper TTS

El proyecto utiliza la voz española `es_ES-davefx-medium`.

Los siguientes archivos deben estar en `data/voices/`:

- `es_ES-davefx-medium.onnx`
- `es_ES-davefx-medium.onnx.json`

Estos archivos no se incluyen en Git porque el modelo de voz
se distribuye por separado.

## Ejecución

Ejecutar los comandos desde la raíz del proyecto.

### Interfaz gráfica

```powershell
.\.venv312\Scripts\python.exe -m principal.interface
```

### Interfaz de consola

```powershell
.\.venv312\Scripts\python.exe -m principal
```

### Asistente por voz

```powershell
.\.venv312\Scripts\python.exe -m principal.activacion_paco
```

El asistente puede activarse diciendo "Hola Paco" y recibe
consultas mediante el micrófono.

Para el funcionamiento completo de voz se requieren los modelos
de reconocimiento de voz, Ollama y Piper TTS.

## Arquitectura

- `principal/`: módulos principales del asistente.
- `data/`: catálogo de máquinas y archivos locales.
- `imagenes/`: imágenes de las máquinas.
- `test/`: pruebas del proyecto.
- `principal/events.py`: sistema de eventos.
- `principal/emma.py`: interpretaciones EMMA.
- `principal/interaction_manager.py`: gestión de interacciones.
- `principal/reconocedor_voz.py`: reconocimiento de voz.
- `principal/voz_salida.py`: síntesis de voz.
- `principal/llm.py`: integración con el modelo local.

## Trabajo colaborativo

El proyecto se desarrolla por módulos para permitir trabajo paralelo.

- Voz: captura, VAD, reconocimiento, síntesis e integración de IA.
- Gestos: reconocimiento visual y procesamiento de gestos.
- Integración: comunicación entre modalidades mediante EventBus y EMMA.

El módulo de gestos se incorporará progresivamente al proyecto.

## Pruebas manuales

A continuación se documentan las pruebas del gestor de interacción.
