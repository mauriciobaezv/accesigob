"""Azure AI Speech: convierte texto a MP3 con una voz neuronal de español de México.

Usa la API REST, que no necesita librerías nativas y funciona igual en
App Service que en Cloud Shell. La API REST no devuelve los tiempos de cada
palabra; la página los estima según la duración del audio para resaltar lo
que se va escuchando.
"""
import html
import os

import requests

VOZ_PREDETERMINADA = os.environ.get("SPEECH_VOZ", "es-MX-DaliaNeural")
LIMITE_CARACTERES = 3000


def recortar(texto: str, limite: int = LIMITE_CARACTERES) -> str:
    """Corta en el último final de oración que quepa en el límite."""
    if len(texto) <= limite:
        return texto
    corte = texto[:limite]
    fin = max(corte.rfind(". "), corte.rfind("? "), corte.rfind("! "))
    return corte[: fin + 1] if fin > 0 else corte


def sintetizar(texto: str, voz: str = VOZ_PREDETERMINADA, velocidad: float = 1.0):
    """Devuelve (mp3_bytes, marcas, texto_usado). marcas va vacía: la página estima los tiempos."""
    clave = os.environ["SPEECH_KEY"]
    region = os.environ["SPEECH_REGION"]
    texto = recortar(texto.strip())
    idioma = "-".join(voz.split("-")[:2])
    porcentaje = f"{round((velocidad - 1) * 100):+d}%"
    ssml = (
        f"<speak version='1.0' xml:lang='{idioma}' xmlns='http://www.w3.org/2001/10/synthesis'>"
        f"<voice name='{voz}'><prosody rate='{porcentaje}'>{html.escape(texto, quote=False)}</prosody></voice>"
        "</speak>"
    )
    respuesta = requests.post(
        f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
        headers={
            "Ocp-Apim-Subscription-Key": clave,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
            "User-Agent": "accesigob",
        },
        data=ssml.encode("utf-8"),
        timeout=60,
    )
    respuesta.raise_for_status()
    return respuesta.content, [], texto
