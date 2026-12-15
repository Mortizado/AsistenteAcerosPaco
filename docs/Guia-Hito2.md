# Aceros Paco · Guía de evaluación del Hito 2

Ejecuta los comandos en PowerShell desde AsistentePaco-GitHub, con la interfaz de Paco cerrada para las grabaciones. En una terminal nueva vuelve a definir la variable.

```powershell
$py = "$HOME\Documents\AsistentePaco\.venv312\Scripts\python.exe"
```

Ejecuta primero `& $py -m principal.diagnostico`. El comando comprueba paquetes, configuración de entrada, Piper y la disponibilidad de Ollama sin grabar audio. Con las dependencias completas, la interfaz calcula energía y trece MFCC con librosa. Si el paquete falta, usa NumPy y avisa del motor en consola. Para la evaluación utiliza librosa y comprueba el motor en el registro.

## 1. Ficha de la sesión

Antes de grabar, anota la fecha, versión del proyecto, participante (P1, P2 o P3), equipo, micrófono, distancia a la boca, ubicación, fuente del ruido y volumen. Pide permiso para grabar y entregar las voces. Mantén constantes la posición y el volumen. Si reproduces ruido de nave desde otro dispositivo, indica que fue una simulación y guarda el origen del audio. No inventes decibelios si no los has medido.

## 2. Detección de voz

```powershell
& $py -m principal.comparar_vad --grabar
```

Prepara una pista de ruido de nave sin voces. El programa solicita 12 tomas de 7 segundos. Pulsa Enter en cada una y espera a ver GRABANDO.

| Tomas | Entorno | Qué hacer |
|---|---|---|
| 1 a 3 | Tranquilo | No hablar |
| 4 a 6 | Tranquilo | Leer la frase indicada |
| 7 a 9 | Ruido de nave | No hablar |
| 10 a 12 | Mismo ruido | Leer la misma serie de frases |

Deja un segundo libre antes y después de hablar. Abre la carpeta de sesión que indica el programa en data/evaluacion_vad. Conserva los WAV originales. Escucha las seis tomas habladas y abre cada SVG en el navegador. Las marcas pequeñas son de 0,1 segundos. En muestras.csv anota inicio_s y fin_s con punto decimal. No modifiques las filas sin habla. Ejemplo ficticio de una línea:

```csv
voz_1.wav,voz,1.2,2.4
```

Vuelve a analizar la sesión con las referencias. Este ejemplo selecciona el último muestras.csv por fecha y muestra la ruta antes del análisis.

```powershell
$m = Get-ChildItem .\data\evaluacion_vad -Recurse -Filter muestras.csv | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$m.FullName
& $py -m principal.comparar_vad --lote $m.FullName
```

El análisis guarda un nuevo resultados.csv. Conserva tanto la carpeta original como la del análisis. Compara falsas activaciones por minuto (60 × FP / segundos sin voz), omisiones y mediana de retraso al final de la frase. Un retraso negativo indica que la respuesta pudo cortarse. No confundas computo_ms con retraso_fin_ms.

## 3. Corpus y reconocimiento

```powershell
& $py -m principal.corpus_voz estado
& $py -m principal.corpus_voz grabar --persona P1 --ambiente silencio
& $py -m principal.corpus_voz grabar --persona P1 --ambiente ruido
```

Repite los dos comandos de grabación con P2 y P3. Cada persona tiene 17 frases distintas y las repite en ambos ambientes. Al terminar cada toma, e permite escucharla, r repetirla, Enter guardarla y s salir sin guardar la toma actual. Las ya guardadas se conservan. Repite si la persona no leyó el guion literalmente. Conserva los errores del reconocedor. No vuelvas a grabar solo porque Whisper se equivocó.

```powershell
& $py -m principal.corpus_voz evaluar
```

Conserva data/corpus con WAV, guion.csv, detalle.csv y resumen.csv. Revisa especialmente las filas con errores de máquina, pieza o cantidad. Una evaluación parcial sirve para comprobar el procedimiento. Para la comparación final verifica 51 tomas por ambiente y los tres participantes.

## 4. Confianza y latencia

Antes de ajustar umbrales, separa las frases 5, 10 y 15 de cada participante en ambas condiciones como comprobación reservada. Selecciona valores con el resto y comprueba después el resultado en esas 18 tomas, sin reajustar con ellas. La tabla automática de confianza es descriptiva y mezcla todas las tomas. Filtra detalle.csv por persona y numero para el ajuste. Si faltan casos de algún tipo, informa de la limitación.

Tras revisar las referencias y completar las 102 tomas, ejecuta `& $py -m principal.calibracion`. Produce data/corpus/calibracion.csv con 84 observaciones de ajuste y 18 reservadas. Las dos versiones de cada frase permanecen juntas. Los costes relativos propuestos son dos unidades por repetir, una por confirmar, dos adicionales por corregir una transcripción errónea en confirmación y cinco por aceptar una errónea. Son supuestos del experimento. Una diferencia de palabras se considera error aunque la intención coincida. El límite superior no baja de 0,80. El informe distingue simulación y configuración activa.

Usa `& $py -m principal.calibracion --aplicar` únicamente después de revisar la propuesta. Si empeora el coste o aumenta los errores aceptados en reserva, no se aplica. Reinicia Paco para cargar data/umbrales.json. Para volver a los valores iniciales conserva el archivo fuera de data o renómbralo. La simulación no evalúa falsas activaciones de la palabra de inicio, que requieren sus propias pruebas.

Para cada pareja de umbrales cuenta las consultas erróneas que pasarían sin confirmar, las confirmaciones y las repeticiones. Compara con 0,50 y 0,80. Comprueba también en el gestor las excepciones por contexto. Nunca omitas la confirmación de escrituras. Documenta una transcripción que falló, el cambio propuesto y su resultado en otra toma.

Registra turnos nuevos con la interfaz, conserva ambos CSV de latencia y usa consultas comparables. Distingue consultas directas y con Ollama. Guarda el resultado de las pruebas de diálogo.

```powershell
& $py -B -m unittest discover -s test -p "*.py" 2>&1 | Tee-Object -FilePath .\data\pruebas_hito2.txt
```

## 5. Generar y conservar el informe

```powershell
$informe = & $py -m principal.informe_hito2
Invoke-Item -LiteralPath $informe
```

Se crea un HTML nuevo en data/informes. El generador elige el último resultados.csv por nombre de carpeta. Para elegir otra sesión usa el parámetro --vad seguido de la ruta de su resultados.csv. Si añades tomas, vuelve a ejecutar la evaluación correspondiente antes de generar el informe.

Completa la ficha, resultados de las pruebas en directo, interpretación y conclusiones en la memoria. Guarda las evidencias de confirmación antes y después de cada intento, y el ejemplo de interrupción. Comprueba el PDF final con un máximo de 15 páginas sin anexos. Entrega aparte el código, el corpus con referencias y un vídeo de hasta tres minutos con una interrupción. Los datos de voz quedan fuera de Git.

Puedes editar el texto en el navegador. Imprime con Ctrl+P y selecciona Guardar como PDF antes de cerrar o recargar la página. Las ediciones en pantalla no se guardan en el HTML.
