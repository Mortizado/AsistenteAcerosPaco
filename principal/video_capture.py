
import cv2
import time

from pathlib import Path

# Grabar video desde la cámara. (segundos de ejecución, tiempo de descate de fotograma, ID de la cámara)
def grabar_video(segundos=10, t_descarte: float=0.033, id_camara: int=0):
	# Guardar el archivo dentro de la carpeta data del proyecto.
    ruta_proyecto = Path(__file__).resolve().parent.parent
    ruta_video = ruta_proyecto / "data" / "video_prueba.avi"
    ruta_video.parent.mkdir(parents=True, exist_ok=True)

    # Definición de codec y VideoWriter
    fourcc = cv2.VideoWriter_fourcc(*'XVID')
    salida = cv2.VideoWriter(ruta_video, fourcc, 30.0, (640,  480))

    print(f"Grabando video durante {segundos} segundos.")

    # Iniciamos captura de video
    cap = cv2.VideoCapture(id_camara)
    cap.set(cv2.CAP_PROP_FPS, 30) # 30 FPS

    tiempo_inicio = time.perf_counter()
    fotogramas_descartados = 0

    if not cap.isOpened():
        print(f"ERROR: No se pudo acceder a la cámara de ID {id_camara}")
        return

    # Bucle mientras siga capturando y no pase el límite de tiempo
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

if __name__ == "__main__":
    grabar_video()