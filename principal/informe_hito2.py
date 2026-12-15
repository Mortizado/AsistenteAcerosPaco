"""Genera un borrador HTML imprimible del Hito 2 sin dependencias externas."""
import argparse
import csv
from datetime import datetime
from html import escape
from pathlib import Path
from statistics import median
from math import ceil

DATOS = Path(__file__).resolve().parents[1] / "data"


def leer(ruta):
    if not ruta.is_file():
        return []
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        return list(csv.DictReader(archivo))


def numero(valor):
    return f"{valor:.1f}".replace(".", ",") if valor is not None else "—"


def valores(filas, campo):
    return [float(f[campo]) for f in filas if f.get(campo)]


def tabla(encabezado, filas):
    def linea(fila, tag):
        return "<tr>" + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in fila) + "</tr>"
    return "<table><thead>" + linea(encabezado, "th") + "</thead><tbody>" + "".join(
        linea(f, "td") for f in filas) + "</tbody></table>"


def pendiente(texto):
    return '<p class="pendiente">Pendiente · ' + escape(texto) + "</p>"


def vad(filas):
    if not filas:
        return pendiente("Grabar la sesión VAD y anotar los intervalos de voz.")
    resumen = []
    for tipo, nombre in (("silencio","Silencio"), ("ruido","Ruido sin voz"),
                         ("voz","Voz en calma"), ("voz_ruido","Voz con ruido")):
        for detector in ("energia", "silero"):
            grupo = [f for f in filas if f["tipo"] == tipo and f["vad"] == detector]
            fp = valores(grupo, "falsos_positivos")
            retraso = valores(grupo, "retraso_fin_ms")
            omisiones = valores(grupo, "omision")
            resumen.append([nombre, detector, len(grupo), numero(sum(valores(grupo, "segundos"))),
                            int(sum(fp)) if fp else "—",
                            f"{int(sum(omisiones))}/{len(omisiones)}" if omisiones else "—",
                            numero(median(retraso)) if retraso else "—", len(retraso)])
    html = tabla(["Condición","VAD","WAV","Seg.","FP","Omisiones","Fin (ms)","n fin"], resumen)
    if any(not f[2] or (f[0].startswith("Voz") and f[-1] < f[2]) for f in resumen):
        html += pendiente("Hay condiciones o tiempos sin medir. Revisar anotaciones, omisiones y cierres fuera del WAV.")
    return html


def corpus(datos):
    filas = leer(datos / "corpus/detalle.csv")
    if not filas:
        return pendiente("Evaluar las grabaciones con principal.corpus_voz evaluar.")
    resumen = []
    for ambiente in ("silencio","ruido"):
        grupo = [f for f in filas if f["ambiente"] == ambiente]
        total = int(sum(valores(grupo,"palabras")))
        errores = int(sum(valores(grupo,"errores")))
        fila = [ambiente, len(grupo), total, errores, numero(100*errores/total) if total else "—"]
        for campo in ("maquina","pieza","cantidad"):
            serie = valores(grupo, "error_"+campo)
            fila.append(f"{int(sum(serie))}/{len(serie)}" if serie else "—")
        resumen.append(fila)
    html = tabla(["Ambiente","Tomas","Palabras","Errores","WER %","Máquina","Pieza","Cantidad"], resumen)
    if any(r[1] != 51 for r in resumen):
        html += pendiente("Resultados parciales. Completar las mismas frases en ambos ambientes antes de comparar.")
    bandas = []
    for titulo, bajo, alto in [("Menos de 0,50",0,.5),("De 0,50 a menos de 0,80",.5,.8),("Desde 0,80",.8,1.01)]:
        grupo = [f for f in filas if f["confianza"] and bajo <= float(f["confianza"]) < alto]
        con_dato = [f for f in grupo if any(f["error_"+k] for k in ("maquina","pieza","cantidad"))]
        fallos = sum(any(f["error_"+k] == "1" for k in ("maquina","pieza","cantidad")) for f in con_dato)
        bandas.append([titulo,len(grupo),len(con_dato),fallos])
    html += tabla(["Confianza","Tomas","Con datos clave","Con algún dato erróneo"],bandas)
    html += f"<p>Tomas sin confianza por falta de transcripción: {sum(not f['confianza'] for f in filas)}. Se incluyen en el WER.</p>"
    ejemplos = [f for f in filas if int(f["errores"]) > 0]
    if ejemplos:
        html += "<h3>Primeros errores observados</h3>" + tabla(["Toma","Referencia","Whisper"], [
            [f["persona"]+" · "+f["ambiente"]+" · "+f["numero"], f["referencia"], f["reconocido"] or "Sin texto"]
            for f in ejemplos[:3]])
    medidas = leer(datos / "corpus/calibracion.csv")
    if medidas:
        html += "<h3>Simulación de umbrales</h3>" + tabla(
            ["Grupo","Opción","Mín.","Máx.","Repetir","Confirmar","Errores aceptados","Coste"],
            [[fila[k] for k in ("grupo","opcion","cmin","cmax","repetir","confirmar","errores_aceptados","coste")]
             for fila in medidas])
        html += "<p>Se reservan las frases 5, 10 y 15 por persona en ambos ambientes. El coste relativo asigna 2 a repetir, 1 a confirmar, 2 adicionales a corregir una confirmación y 5 a aceptar texto con errores. Es una simulación por frase, sin excepciones contextuales.</p>"
    return html


def histograma(titulo, serie):
    if not serie:
        return "<div><b>"+titulo+"</b><p>Sin mediciones.</p></div>"
    paso = max(1, ceil(max(serie)/10))
    conteos = [0]*10
    for valor in serie:
        conteos[min(9, max(0, int(valor/paso)))] += 1
    partes = [f'<div><b>{titulo}</b><br>n = {len(serie)} · Mediana {numero(median(serie))} ms',
              '<svg viewBox="0 0 330 122" role="img" aria-label="Histograma en milisegundos">']
    for i, n in enumerate(conteos):
        x, h = 15+30*i, 70*n/max(conteos)
        partes.append(f'<rect x="{x}" y="{92-h}" width="28" height="{h}" fill="#116e77"/>')
        if n:
            partes.append(f'<text x="{x+14}" y="{87-h}">{n}</text>')
    for i in (0, 5, 10):
        partes.append(f'<text x="{15+30*i}" y="111">{i*paso}</text>')
    partes.append('<path d="M15 93H315" stroke="#516473"/></svg></div>')
    return "".join(partes)


def latencia(filas):
    if not filas:
        return pendiente("Registrar turnos de voz completos en la interfaz.")
    totales = []
    for uso, etiqueta in (("False","Directa"),("True","Con Ollama")):
        grupo = [r for r in filas if r["uso_ollama"] == uso]
        ms = valores(grupo, "habla_a_audio_ms")
        if ms:
            totales.append([etiqueta,len(ms),numero(median(ms)),sum(x<=800 for x in ms),
                            len(grupo)-len(valores(grupo,"primer_fragmento_ollama_ms")) if uso=="True" else "—"])
    html = tabla(["Ruta","Turnos","Mediana (ms)","Hasta 800 ms","Sin primer fragmento"], totales)
    etapas = [("vad_fin_ms","Fin de voz a cierre VAD"),("whisper_ms","Transcripción"),
              ("primer_fragmento_ollama_ms","Primer fragmento de Ollama"),
              ("transcripcion_a_piper_ms","Transcripción a primer audio sintetizado"),
              ("piper_a_audio_ms","Síntesis a salida de audio"),("habla_a_audio_ms","Fin de voz a salida de audio")]
    if "ollama_total_ms" in filas[0]:
        etapas.extend([("ollama_total_ms","Petición a Ollama"),("piper_sintesis_ms","Síntesis inicial de Piper")])
    html += '<div class="graficos">' + "".join(histograma(t, valores(filas,k)) for k,t in etapas) + "</div>"
    if filas and "estado_ollama" in filas[0]:
        from collections import Counter
        casos = Counter(f["estado_ollama"] for f in filas)
        html += "<p>Estado de los turnos · " + " · ".join(
            f"{escape(k)}: {n}" for k, n in sorted(casos.items())) + "</p>"
    return html


ESTILO = """@page{size:A4;margin:15mm}body{background:#eef2f4;color:#193446;font:15px/1.43 'Segoe UI',Arial,sans-serif;margin:0}
main{max-width:840px;margin:auto}section{background:white;margin:20px auto;padding:36px;break-before:page}
section:first-child{break-before:auto}small{color:#116e77;font-weight:bold;letter-spacing:1.4px}
h1,h2{font-size:27px;line-height:1.16;margin:10px 0 16px}h3{color:#116e77;font-size:17px;margin:18px 0 4px}
p{margin:6px 0 12px}.pendiente{border-left:3px solid #d18b2f;padding:5px 12px;background:#fff7e8}
table{border-collapse:collapse;width:100%;font-size:13px;margin:12px 0}td,th{border-bottom:1px solid #cad8dd;padding:6px;text-align:left}
th{background:#e5f2f2;color:#11535c}tr,.graficos div{break-inside:avoid}.graficos{display:grid;grid-template-columns:1fr 1fr;gap:12px;font-size:13px}
svg{display:block;width:100%;height:122px}text{text-anchor:middle;font-size:11px;fill:#193446}
@media print{body{background:white;font-size:10pt}section{padding:0;margin:0}table,.graficos{font-size:9pt}svg{height:27mm}td,th{padding:4px}}"""


def generar(datos, resultados=None):
    if resultados is None:
        resultados = max((datos/"evaluacion_vad").glob("*/resultados.csv"), default=None)
    origen = escape(str(resultados.parent.name)) if resultados else "Sin sesión"
    from .calibracion import umbrales
    from .prompt_voz import PROMPT_SISTEMA
    a, b = umbrales(datos / "umbrales.json")
    paginas = []
    def pagina(titulo, contenido):
        paginas.append(f'<section><small>ACEROS PACO · HITO 2 &nbsp; / &nbsp; {len(paginas)+1:02d}</small><h2>{titulo}</h2>{contenido}</section>')

    pagina("Diálogo por voz en el taller", """
    <p>Universidad de Jaén · Interfaces de Usuario Multimodales · Borrador de trabajo</p>
    <h3>Objetivo y funcionamiento</h3>
    <p>El operario consulta datos técnicos, abre despieces, navega, registra incidencias, dicta partes y corrige o cancela solicitudes mediante la voz. El catálogo contiene datos simulados de dos máquinas y veinte piezas.</p>
    <p>El micrófono captura audio mono a 16 kHz y 16 bits. El detector de actividad vocal (VAD) delimita la frase. En espera, Paco compara el inicio de la frase con patrones acústicos locales (MFCC y DTW). Tras detectar el saludo, Faster Whisper transcribe la consulta en español con vocabulario del taller. El componente de voz entrega una interpretación EMMA al gestor mediante el bus de eventos. El gestor conserva la máquina, la pieza y la tarea confirmadas. Resuelve consultas directas o solicita una propuesta a Ollama y responde mediante Piper.</p>
    <h3>Herramientas de interpretación</h3>""" + tabla(["Herramienta","Parámetros","Acción"], [
    ["consultar_piezas","Máquina","Reversible"],["consultar_dato","Máquina, pieza y dato","Reversible"],
    ["mostrar_despiece","Máquina","Reversible"],["navegar","Dirección","Reversible"],
    ["registrar_incidencia","Máquina, pieza y estado","Requiere confirmación"],
    ["anadir_parte","Detalle dictado","Requiere confirmación"]]) + """
    <h3>Instrucciones del modelo</h3>
    <blockquote>""" + escape(PROMPT_SISTEMA.strip()) + """ […]</blockquote>
    <p>El prompt de principal/prompt_voz.py advierte que el reconocimiento puede fallar, limita la propuesta a una herramienta y ordena abstenerse ante ambigüedad. El programa incorpora el vocabulario y el contexto confirmado en cada turno. El gestor valida la propuesta e impide que el modelo confirme por el operario.</p>""" +
    pendiente("Añadir autores, fecha, versión del código, equipo, micrófono, distancia y fuente de ruido."))

    pagina("Detección de voz con y sin ruido", """
    <p>El protocolo propone tres tomas de siete segundos por condición. Se reproducen los mismos WAV en bloques de 512 muestras para los dos detectores. Las referencias se anotan escuchando la grabación y revisando la forma de onda sin las predicciones del detector.</p>
    <h3>Piloto técnico con ruido sintético</h3><p>En nueve segundos de ruido artificial sin voz, energía produjo dos falsas activaciones y Silero ninguna. Ambos detectaron actividad en las dos grabaciones originales. Esta muestra no permite generalizar al ruido industrial.</p>
    <h3>Sesión experimental · """ + origen + "</h3>" + vad(leer(resultados) if resultados else []) + """
    <p>FP cuenta tramos fuera del habla anotada. Las omisiones se expresan sobre el número de tomas anotadas. Fin es la mediana del instante de cierre menos el final de voz de referencia. Un valor negativo señala un corte temprano. Se excluyen de esa mediana los cierres que precisaron silencio artificial.</p>""" +
    pendiente("Indicar la fuente de ruido, comparar las falsas activaciones por minuto y justificar el detector elegido con el retraso y las omisiones."))

    pagina("Reconocimiento y confianza", """
    <p>El diseño propone 51 frases distintas entre tres personas, 17 por participante. Cada persona repite su grupo en silencio y con ruido. El guion se contrasta con lo pronunciado. Los resultados corresponden a Silero y Whisper con idioma español.</p>
    <p>WER (%) = 100 × (sustituciones + inserciones + borrados) / palabras de referencia. Se suman los errores por ambiente. Se normalizan mayúsculas, tildes, puntuación y numerales del guion. Las tomas sin texto cuentan como borrados. Las tres últimas columnas indican errores sobre frases que contienen el dato.</p>""" + corpus(datos) + """
    <h3>Revisión de umbrales</h3><p>Valores activos (mínimo y máximo): """ + f"{a:.2f} y {b:.2f}." + """ Los valores iniciales son 0,50 y 0,80. La confianza se estima a partir de los segmentos de Whisper. Se conserva la menor confianza entre los tramos reconocidos del WAV. El gestor admite excepciones para consultas contextuales y exige confirmación explícita para escrituras.</p>""" +
    pendiente("Comparar los fallos por banda y ambiente. Justificar los umbrales propuestos y comprobarlos en tomas reservadas antes de concluir."))

    for archivo, titulo in [("latencia_voz.csv","Latencia histórica"),("latencia_voz_v2.csv","Latencia tras los cambios")]:
        filas = leer(datos/archivo)
        if not filas and archivo.endswith("v2.csv"):
            continue
        pagina(titulo, f"<p>Fuente: {archivo}. El primer sonido se aproxima por la entrega del primer bloque al dispositivo. El objetivo es 800 ms desde el fin del habla.</p>" + latencia(filas) +
               "<p>Los ejes horizontales indican milisegundos. Cada barra indica la frecuencia del intervalo. Las etapas se solapan y no deben sumarse. La ausencia de primer fragmento no identifica por sí sola la causa.</p>")

    pagina("Optimización y pruebas de diálogo", """
    <h3>Experimento de transcripción</h3>
    <p>Se comparó Whisper base en CPU con INT8 sobre dos WAV. Después del calentamiento se alternaron seis rondas por archivo y configuración. La mediana de 12 mediciones por configuración pasó de 971,1 ms con ancho de búsqueda 5 a 799,4 ms con ancho 1. La reducción fue del 17,7 %. Ambos ajustes devolvieron el mismo texto en esas dos grabaciones.</p>
    <p>Son tiempos de transcripción. La comparación del sistema completo requiere registrar nuevos turnos equivalentes, separar las consultas con y sin Ollama y revisar el WER del corpus. La nueva versión limita a ocho segundos la espera del primer fragmento y a doce la petición completa.</p>
    <h3>Pruebas de seguridad e interrupción</h3>
    <p>Las pruebas automatizadas usan una base temporal y audio simulado. Verifican que una confirmación débil, una negativa o una sesión cerrada no guarden la incidencia y que repetir la respuesta no duplique el registro. Las pruebas de interrupción comprueban el corte de salida y la conservación de frases completas. La cancelación del cliente de Ollama se prueba con un servidor simulado.</p>
    <p>La interfaz utiliza auriculares para reducir el eco. Al interrumpir, descarta la frase parcial porque carece de tiempos por palabra. La síntesis en curso puede tardar hasta devolver el fragmento actual.</p>""" +
    tabla(["Prueba en directo","Resultado esperado","Evidencia por añadir"],[
    ["Cancelar una incidencia","Cero filas nuevas","Antes y después"],
    ["Confirmar y pedir que repita","Una única fila nueva","Identificador"],
    ["Interrumpir la lista de piezas","Responde a la nueva consulta","Vídeo y transcripción"],
    ["Interrumpir y decir «repite»","Solo frases completas o aviso","Comparar con audio"]]) +
    pendiente("Registrar resultados reales, fallos y cambios. Adjuntar corpus y referencias. Preparar vídeo de hasta tres minutos con una interrupción."))
    return '<!doctype html><html lang="es"><meta charset="utf-8"><title>Aceros Paco · Hito 2</title><style>'+ESTILO+'</style><main contenteditable="true">' + "".join(paginas) + "</main></html>"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vad", type=Path, help="Ruta a resultados.csv de la sesión elegida")
    args = parser.parse_args()
    if args.vad and not args.vad.is_file():
        parser.error("No se encuentra el CSV de la sesión")
    destino = DATOS / "informes" / datetime.now().strftime("Hito2_%Y%m%d_%H%M%S_%f.html")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(generar(DATOS, args.vad), encoding="utf8")
    print(destino)


if __name__ == "__main__":
    main()
