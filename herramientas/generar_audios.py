"""Genera con Azure AI Speech los MP3 de los trámites de ejemplo.

Lee herramientas/textos.json y escribe en servicio/static/audio/ un MP3 por texto
y manifest.json, que la página usa para saber qué audios hay.

desplegar.sh lo corre solo. Para correrlo a mano:
  export SPEECH_KEY=... SPEECH_REGION=canadacentral
  python3 herramientas/generar_audios.py --voz es-MX-JorgeNeural
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "servicio"))

import tts  # noqa: E402  (módulo compartido con la aplicación)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--textos", default=RAIZ / "herramientas" / "textos.json", type=Path)
    ap.add_argument("--salida", default=RAIZ / "servicio" / "static" / "audio", type=Path)
    ap.add_argument("--voz", default=tts.VOZ_PREDETERMINADA)
    args = ap.parse_args()

    textos = json.loads(args.textos.read_text(encoding="utf-8"))
    args.salida.mkdir(parents=True, exist_ok=True)

    clips = {}
    for clave, texto in textos.items():
        mp3, marcas, usado = tts.sintetizar(texto, voz=args.voz)
        archivo = f"{clave}.mp3"
        (args.salida / archivo).write_bytes(mp3)
        clips[clave] = {"archivo": archivo, "texto": usado, "marcas": marcas}
        print(f"  {archivo:28s} {len(mp3) // 1024:4d} KB")

    manifiesto = {
        "voz": args.voz,
        "generado": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "clips": clips,
    }
    (args.salida / "manifest.json").write_text(json.dumps(manifiesto, ensure_ascii=False), encoding="utf-8")
    print(f"  {len(clips)} audios listos")


if __name__ == "__main__":
    main()
