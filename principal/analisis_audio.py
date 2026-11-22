
from pathlib import Path

import numpy as np
import librosa
import librosa.display

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


# Analizar la señal grabada por nuestro micrófono.
def analizar_audio():

    # Buscar el WAV que ya hemos creado.
    ruta_proyecto = Path(__file__).resolve().parent.parent
    ruta_audio = ruta_proyecto / "data" / "audio_prueba.wav"

    if not ruta_audio.exists():
        print("No se encontró audio_prueba.wav.")
        return

    # Cargar la señal sin cambiar su frecuencia original.
    audio, frecuencia = librosa.load(
        str(ruta_audio),
        sr=None,
        mono=True
    )

    # Dividir el audio en ventanas para analizarlo.
    salto = 256

    # Calcular la energía RMS de cada ventana.
    energia = librosa.feature.rms(
        y=audio,
        frame_length=1024,
        hop_length=salto
    )[0]

    tiempos = librosa.times_like(
        energia,
        sr=frecuencia,
        hop_length=salto
    )

    # Calcular el espectrograma.
    espectro = librosa.stft(
        audio,
        n_fft=1024,
        hop_length=salto
    )

    espectrograma_db = librosa.amplitude_to_db(
        np.abs(espectro),
        ref=np.max
    )

    # Extraer 13 coeficientes MFCC.
    mfcc = librosa.feature.mfcc(
        y=audio,
        sr=frecuencia,
        n_mfcc=13,
        hop_length=salto
    )

    # Crear cuatro gráficos en una sola imagen.
    figura, ejes = plt.subplots(
        4, 1,
        figsize=(11, 10),
        layout="constrained"
    )

    # Gráfico 1: forma de onda.
    librosa.display.waveshow(
        audio,
        sr=frecuencia,
        ax=ejes[0]
    )
    ejes[0].set_title("1. Forma de onda")

    # Gráfico 2: energía RMS.
    ejes[1].plot(tiempos, energia)
    ejes[1].set_title("2. Energía RMS")
    ejes[1].set_xlabel("Tiempo (segundos)")

    # Gráfico 3: espectrograma.
    imagen_espectro = librosa.display.specshow(
        espectrograma_db,
        sr=frecuencia,
        hop_length=salto,
        x_axis="time",
        y_axis="linear",
        ax=ejes[2]
    )
    ejes[2].set_title("3. Espectrograma")
    figura.colorbar(imagen_espectro, ax=ejes[2])

    # Gráfico 4: coeficientes MFCC.
    imagen_mfcc = librosa.display.specshow(
        mfcc,
        sr=frecuencia,
        hop_length=salto,
        x_axis="time",
        ax=ejes[3]
    )
    ejes[3].set_title("4. Coeficientes MFCC")
    figura.colorbar(imagen_mfcc, ax=ejes[3])

    # Guardar los gráficos para poder abrirlos en VS Code.
    ruta_salida = ruta_proyecto / "data" / "analisis_audio.png"

    figura.savefig(
        ruta_salida,
        dpi=150
    )

    plt.close(figura)

    print("Frecuencia:", frecuencia)
    print("Duración:", round(len(audio) / frecuencia, 2), "segundos")
    print("MFCC calculados:", mfcc.shape[0])
    print("Gráficos guardados en:", ruta_salida)


if __name__ == "__main__":
    analizar_audio()
