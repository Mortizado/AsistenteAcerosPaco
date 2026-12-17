
import cv2
import time

from pathlib import Path
import mediapipe as mp

# Analizar los fotogramas del video grabado por la cámara.
def analizar_video(segundos=10, t_descarte: float=0.033, id_camara: int=0):
	# Guardar el archivo dentro de la carpeta data del proyecto.
    ruta_proyecto = Path(__file__).resolve().parent.parent
    ruta_video = ruta_proyecto / "data" / "video_prueba.avi"
    ruta_video.parent.mkdir(parents=True, exist_ok=True)
    ruta_modelo = ruta_proyecto / "data" / "gesture_recognizer.task"

    # Configuración de mediapipe
    BaseOptions = mp.tasks.BaseOptions
    GestureRecognizer = mp.tasks.vision.GestureRecognizer
    GestureRecognizerOptions = mp.tasks.vision.GestureRecognizerOptions
    VisionRunningMode = mp.tasks.vision.RunningMode

    options = GestureRecognizerOptions(
        base_options=BaseOptions(model_asset_path=str(ruta_modelo)),
        running_mode=VisionRunningMode.LIVE_STREAM,
        num_hands=2,
        result_callback=resultado_callback,
    )

    # Definición de codec y VideoWriter
    fps = 30
    fourcc = cv2.VideoWriter_fourcc(*'XVID')
    salida = cv2.VideoWriter(ruta_video, fourcc, fps, (640,  480))

    print(f"Grabando video durante {segundos} segundos.")

    # Iniciamos captura de video
    cap = cv2.VideoCapture(id_camara)
    cap.set(cv2.CAP_PROP_FPS, fps)

    tiempo_inicio = time.perf_counter()
    fotogramas_descartados = 0

    if not cap.isOpened():
        print(f"ERROR: No se pudo acceder a la cámara de ID {id_camara}")
        return

    id_frame = 0

    with GestureRecognizer.create_from_options(options) as recognizer:
        while cap.isOpened() and time.perf_counter()-tiempo_inicio < segundos:
            t_inicio_frame = time.perf_counter()

            ret, frame = cap.read()

            # Voltear fotograma en el eje X
            frame = cv2.flip(frame, 1)

            # Descartar fotograma si supera el tiempo de descarte
            if time.perf_counter()-t_inicio_frame > t_descarte:
                fotogramas_descartados += 1
                continue

            # Si el fotograma ha sido leido correctamente, ret es verdadero
            if not ret:
                print("Captura de fotograma de video fallida, descartando...")
                fotogramas_descartados += 1
                continue

            # Reconocimiento de Mediapipe
            timestamp_ms = int((id_frame / fps) * 1000)
            id_frame += 1

            bucle_procesamiento(frame, recognizer, timestamp_ms)

            # Escribimos el fotograma en el video
            salida.write(frame)
            
            # Mostramos el fotograma actual en pantalla
            cv2.imshow("frame", frame)
            if cv2.waitKey(1) == ord('q'):
                break

        cap.release()
        salida.release()
        cv2.destroyAllWindows()

        print("Grabación guardada en:", ruta_video)
        print("Fotogramas descartados:", fotogramas_descartados)

def bucle_procesamiento(frame, recognizer, timestamp_ms):
    # Conversión BGR a RGB
    frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_imagen = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
    recognizer.recognize_async(mp_imagen, timestamp_ms)

def resultado_callback(result, output_image: mp.Image, timestamp_ms: int):
    texto_gestos = "["
    primero = True

    for i, gestos_mano in enumerate(result.gestures, start=1):
        for gesto in gestos_mano:
            if primero:
                primero = False
            else:
                texto_gestos += ", "
            texto_gestos += f"Mano {i}: {gesto.category_name} ({gesto.score:.2f})"

    texto_gestos += "]"

    print(f"Gestos en {timestamp_ms} ms: {texto_gestos}")

if __name__ == "__main__":
    analizar_video()