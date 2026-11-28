"""Servicio de AccesiGob en Azure App Service.

Rutas:
  GET  /                      la página (static/index.html)
  GET  /api/salud             la página lo usa para saber si hay servicio real
  POST /api/procesar          sube un archivo y ejecuta el flujo completo
  GET  /api/documentos        últimos documentos procesados
  GET  /api/documentos/<id>   un documento
  GET  /api/audio/<id>        MP3 generado por Azure AI Speech
  POST /eventos?clave=...     lo llama Event Grid cuando alguien deja un archivo en el contenedor «entrada»
"""
import hmac
import io
import logging
import os
import re
import threading

from flask import Flask, abort, jsonify, request, send_file

import pipeline
import tts

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("accesigob")

app = Flask(__name__, static_folder="static", static_url_path="")
app.config["MAX_CONTENT_LENGTH"] = pipeline.MAX_BYTES + 1024 * 1024

CODIGO_ACCESO = os.environ.get("CODIGO_ACCESO", "")
CLAVE_EVENTOS = os.environ.get("CLAVE_EVENTOS", "")
ID_VALIDO = re.compile(r"^[a-f0-9]{12}$")


def error(mensaje: str, status: int, paso: str | None = None):
    return jsonify({"error": mensaje, "paso": paso}), status


@app.get("/")
def inicio():
    return app.send_static_file("index.html")


@app.get("/api/salud")
def salud():
    return jsonify({
        "ok": True,
        "requiere_codigo": bool(CODIGO_ACCESO),
        "modelo": pipeline.OPENAI_MODELO,
        "voz": tts.VOZ_PREDETERMINADA,
        "base": pipeline.NOMBRE_BASE,
    })


@app.post("/api/procesar")
def procesar():
    if CODIGO_ACCESO and not hmac.compare_digest(request.headers.get("X-Codigo-Acceso", ""), CODIGO_ACCESO):
        return error("El código de acceso no es correcto.", 401)
    archivo = request.files.get("archivo")
    if archivo is None or not archivo.filename:
        return error("No llegó ningún archivo.", 400)
    contenido = archivo.read()
    try:
        registro = pipeline.procesar(contenido, archivo.filename, archivo.mimetype, origen="web")
    except pipeline.ErrorUsuario as e:
        return error(str(e), 400, getattr(e, "etapa", None))
    except Exception as e:
        log.exception("Falló el procesamiento de %s", archivo.filename)
        return error("No pudimos procesar el archivo. Intenta de nuevo en unos minutos.", 500, getattr(e, "etapa", None))
    return jsonify(pipeline.publico(registro))


@app.get("/api/documentos")
def documentos():
    try:
        return jsonify(pipeline.recientes())
    except Exception:
        log.exception("No se pudo leer la base de datos")
        return error("No pudimos cargar la lista de documentos.", 500)


@app.get("/api/documentos/<doc_id>")
def documento(doc_id):
    if not ID_VALIDO.match(doc_id):
        abort(404)
    registro = pipeline.obtener(doc_id)
    if registro is None:
        abort(404)
    return jsonify(pipeline.publico(registro))


@app.get("/api/audio/<doc_id>")
def audio(doc_id):
    if not ID_VALIDO.match(doc_id):
        abort(404)
    try:
        datos = pipeline.descargar_audio(doc_id)
    except Exception:
        abort(404)
    respuesta = send_file(io.BytesIO(datos), mimetype="audio/mpeg", download_name=f"{doc_id}.mp3")
    respuesta.headers["Cache-Control"] = "private, max-age=3600"
    return respuesta


# ---------------------------------------------------------------------------
# Event Grid
# ---------------------------------------------------------------------------
PREFIJO = f"/blobServices/default/containers/{pipeline.CONTENEDOR_ENTRADA}/blobs/"


def _procesar_blob(nombre: str, doc_id: str):
    try:
        if pipeline.ya_procesado(doc_id):
            return  # evento repetido
        contenido, mime = pipeline.descargar_entrada(nombre)
        pipeline.procesar(contenido, nombre, mime, origen="contenedor",
                          ruta=f"{pipeline.CONTENEDOR_ENTRADA}/{nombre}", doc_id=doc_id)
        log.info("Procesado desde el contenedor: %s", nombre)
    except (pipeline.ErrorUsuario, FileNotFoundError) as e:
        log.warning("Se omitió %s: %s", nombre, e)
    except Exception:
        log.exception("Falló el procesamiento de %s", nombre)


@app.post("/eventos")
def eventos():
    if not CLAVE_EVENTOS or not hmac.compare_digest(request.args.get("clave", ""), CLAVE_EVENTOS):
        abort(401)
    lista = request.get_json(silent=True) or []
    if isinstance(lista, dict):
        lista = [lista]
    for ev in lista:
        tipo = ev.get("eventType", "")
        if tipo == "Microsoft.EventGrid.SubscriptionValidationEvent":
            # Event Grid comprueba que la dirección es nuestra antes de mandar eventos
            return jsonify({"validationResponse": ev.get("data", {}).get("validationCode", "")})
        if tipo != "Microsoft.Storage.BlobCreated":
            continue
        asunto = ev.get("subject", "")
        if not asunto.startswith(PREFIJO):
            continue
        nombre = asunto[len(PREFIJO):]
        if nombre.startswith("web/") or nombre.endswith("/"):
            continue  # lo subió la página: ya se procesó en /api/procesar
        version = ev.get("data", {}).get("eTag") or ev.get("id", "")
        doc_id = pipeline.id_para_objeto(pipeline.CONTENEDOR_ENTRADA, nombre, version)
        # Event Grid espera respuesta en pocos segundos: el trabajo sigue en segundo plano
        threading.Thread(target=_procesar_blob, args=(nombre, doc_id), daemon=True).start()
    return ("", 200)


@app.errorhandler(413)
def demasiado_grande(_):
    return error("El archivo pesa más de 25 MB. Sube uno más ligero.", 413)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=True)
