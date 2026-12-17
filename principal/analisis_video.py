
import cv2
import time

from pathlib import Path
import mediapipe as mp

# Analizar los fotogramas del video grabado por la cámara.
def analizar_video():
    # Buscar el AVI que ya hemos creado.
    ruta_proyecto = Path(__file__).resolve().parent.parent
    ruta_video = ruta_proyecto / "data" / "video_prueba.avi"
    ruta_modelo = ruta_proyecto / "data" / "gesture_recognizer.task"

    if not ruta_video.exists():
        print("No se encontró video_prueba.avi.")
        return

    # Configuración de mediapipe
    BaseOptions = mp.tasks.BaseOptions
    GestureRecognizer = mp.tasks.vision.GestureRecognizer
    GestureRecognizerOptions = mp.tasks.vision.GestureRecognizerOptions
    VisionRunningMode = mp.tasks.vision.RunningMode

    options = GestureRecognizerOptions(
        base_options=BaseOptions(model_asset_path=str(ruta_modelo)),
        running_mode=VisionRunningMode.VIDEO,
        num_hands=2,
    )

    # Cargar fotogramas del video.
    cap = cv2.VideoCapture(ruta_video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    id_frame = 0

    with GestureRecognizer.create_from_options(options) as recognizer:
        while cap.isOpened():
            ret, frame = cap.read()

            # Si el fotograma ha sido leido correctamente, ret es verdadero
            if not ret:
                print("Lectura de fotograma de video fallida, saliendo...")
                break

            timestamp_ms = int((id_frame / fps) * 1000)
            id_frame += 1

            resultado = bucle_procesamiento(frame, recognizer, timestamp_ms)

            if resultado.gestures:
                gesto = resultado.gestures[0][0]
                print(f"Frame {id_frame} ({timestamp_ms} ms): {gesto.category_name} ({gesto.score:.2f})")
            
            # Mostramos el fotograma actual en pantalla
            cv2.imshow("frame", frame)
            if cv2.waitKey(1) == ord('q'):
                break

        cap.release()
        cv2.destroyAllWindows()

def bucle_procesamiento(frame, recognizer, timestamp_ms):
    # Conversión BGR a RGB
    frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    mp_imagen = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
    
    return recognizer.recognize_for_video(mp_imagen, timestamp_ms)

if __name__ == "__main__":
    analizar_video()