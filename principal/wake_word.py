"""Detector local de palabras de activación mediante alineamiento temporal."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np

from .audio_capture import FRECUENCIA
from .comparar_vad import leer
from .rasgos_audio import _filtros, SALTO, VENTANA


def rasgos(audio):
    x = np.asarray(audio, dtype=np.float32)
    if len(x) < 3200:
        return np.empty((0, 12)), 0
    ventanas = np.lib.stride_tricks.sliding_window_view(x, VENTANA)[::SALTO]
    rms = np.sqrt(np.mean(ventanas**2, axis=1))
    indices = np.flatnonzero(rms > max(.0005, rms.max() * .09))
    if not len(indices):
        return np.empty((0, 12)), 0
    # Ignorar un golpe corto aislado antes del saludo.
    a, b = indices[0], indices[-1] + 1
    for i in np.flatnonzero(np.diff(indices) > 15):
        if indices[i] - a >= 12 or indices[i + 1] - a > 42:
            break
        a = indices[i+1]
    senal = ventanas[a:b] * np.hanning(VENTANA)
    espectro = np.abs(np.fft.rfft(senal,axis=1))**2
    banco, dct = _filtros()
    mel = espectro @ banco.T
    cep = np.log(mel + mel.max()*1e-7 + 1e-12) @ dct[1:].T
    cep -= np.mean(cep[:40],axis=0)
    return cep / np.maximum(np.linalg.norm(cep,axis=1,keepdims=True), 1e-6), int(a*SALTO)


def distancia(ref, x):
    """DTW con límite de velocidad y extremo derecho libre para admitir una orden."""
    n = len(ref)
    m = min(len(x), int(1.7*n))
    if m < max(16, int(.60*n)):
        return 1., 0
    costes = 1 - ref @ x[:m].T
    previo = np.full(m+1,np.inf)
    previo[0] = 0
    for fila in costes:
        # Coste horizontal o vertical al comprimir o estirar el tiempo.
        prefijo = np.cumsum(fila + .16)
        base = np.minimum(previo[:-1],previo[1:] + .16) + fila
        previo[1:] = prefijo + np.minimum.accumulate(base-prefijo)
        previo[0] = np.inf
    inicio = max(16,int(.60*n))
    candidatos = previo[inicio:] / ((n+np.arange(inicio,m+1))/2)
    mejor = int(np.argmin(candidatos))
    return float(candidatos[mejor]), inicio + mejor


DATOS = Path(__file__).resolve().parents[1] / "data"
PERFIL = DATOS / "activacion_local.npz"
# Solo se aprovecha el WAV previamente identificado como «Hola Paco».
# Un archivo de prueba distinto no se convierte automáticamente en activador.
MUESTRA = "60d225947c28df5e08bcfd7b38b7e478c430d19b2e8e0f195615a95311290abd"
SALUDOS = ("Hola Paco", "Hola, Paco", "Hey Paco", "Oye Paco", "Ayúdame Paco", "Paco ayúdame")
CONTRASTES = ("Hola Pablo", "Hola Pato", "Hola Marcos", "Ahora Paco")


def plantilla(audio):
    f, _ = rasgos(audio)
    if not 20 <= len(f) <= 115:
        raise ValueError("Pronuncia solo el saludo, con claridad y sin pausas largas.")
    return f


def sintetizar(voz, frase):
    trozos = list(voz.synthesize(frase))
    x = np.concatenate([f.audio_float_array for f in trozos])
    return np.interp(np.arange(0, len(x), trozos[0].sample_rate / FRECUENCIA),
                     np.arange(len(x)), x).astype(np.float32)


class DetectorPaco:
    """Comparar el prefijo acústico. Un resultado None no abre el reconocedor."""
    def __init__(self, referencias, contrastes=()):
        if not referencias:
            raise ValueError("Faltan referencias de activación. Ejecuta python -m principal.wake_word")
        self.referencias = tuple(referencias)
        self.contrastes = tuple(contrastes)

    def detectar(self, audio):
        # Ventana acotada: no buscar dentro de conversaciones de terceros.
        f, offset = rasgos(audio[:int(2.6 * FRECUENCIA)])
        if len(f) < 16:
            return None
        (coste, fin), nombre = min((distancia(ref, f), nombre)
                                  for nombre, ref in self.referencias)
        if coste > 0.47:
            return None
        if any(distancia(ref, f)[0] < coste + 0.035 for ref in self.contrastes):
            return None
        # Una pausa tras el saludo no es parte de la consulta.
        corte = offset + fin * SALTO
        resto = audio[corte:]
        voz_restante = len(f) - fin
        if voz_restante < 10 and len(audio) <= int(2.6 * FRECUENCIA):
            resto = audio[:0]
        return nombre, resto, coste


@lru_cache(maxsize=1)
def cargar_detector():
    referencias = []
    contrastes = []
    wav = DATOS / "activacion_prueba.wav"
    if wav.is_file() and sha256(wav.read_bytes()).hexdigest() == MUESTRA:
        referencias.append(("Hola Paco", plantilla(leer(wav).astype(np.float32) / 32768)))
    if PERFIL.exists():
        with np.load(PERFIL, allow_pickle=False) as perfil:
            referencias.extend(("Hola Paco", perfil[k]) for k in perfil.files)
    try:
        from .voz_salida import precargar_voz
        voz = precargar_voz()
        for texto in SALUDOS:
            referencias.append((texto.replace(",", ""), plantilla(sintetizar(voz, texto))))
        for texto in CONTRASTES:
            contrastes.append(plantilla(sintetizar(voz, texto)))
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        print(f"No se pudieron preparar todas las referencias de Piper: {exc}")
    return DetectorPaco(referencias, contrastes)


def main():
    """Alta voluntaria: guardar solo rasgos acústicos de tres saludos."""
    from .audio_capture import escuchar_frase
    print("Cierra la interfaz. Se guardarán tres patrones de voz locales, sin WAV.")
    if PERFIL.exists() and input("¿Reemplazar tus patrones anteriores? [s/N] ").strip().lower() != "s":
        return
    from .audio_capture import _modelo_silero
    _modelo_silero()
    ejemplos = []
    while len(ejemplos) < 3:
        input(f"Toma {len(ejemplos)+1}/3. Pulsa Enter y di únicamente Hola Paco. ")
        audio = escuchar_frase(segundos_espera=8)
        if audio is None:
            print("No detecté voz. Repite la toma.")
            continue
        try:
            ejemplos.append(plantilla(audio))
        except ValueError as exc:
            print(exc)
    temporal = PERFIL.with_suffix(".tmp.npz")
    np.savez_compressed(temporal, *ejemplos)
    temporal.replace(PERFIL)
    print("Perfil guardado. Vuelve a abrir Paco.")


if __name__ == "__main__":
    main()
