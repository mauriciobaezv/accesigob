"""Flujo real de AccesiGob en Azure.

archivo ─► Blob Storage ─► Document Intelligence (lee PDF e imágenes)
        ─► Modelo de lenguaje (lenguaje claro + texto alternativo de imágenes):
           API de Gemini (nivel gratuito), o Azure OpenAI si la suscripción lo permite
        ─► Azure AI Speech (MP3 con voz de español de México)
        ─► Table Storage (resultado y métricas), o Cosmos DB si hay COSMOS_ENDPOINT
"""
import base64
import datetime as dt
import json
import hashlib
import logging
import os
import time
import uuid

import requests
from azure.core.exceptions import ResourceNotFoundError
from azure.cosmos import CosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from azure.data.tables import TableServiceClient
from azure.storage.blob import BlobServiceClient, ContentSettings
from pydantic import BaseModel, Field

import legibilidad
import tts

log = logging.getLogger("accesigob")

# ---------------------------------------------------------------------------
# Configuración (la define desplegar.sh como «App settings» de App Service)
# ---------------------------------------------------------------------------
CONTENEDOR_ENTRADA = os.environ.get("BLOB_ENTRADA", "entrada")
CONTENEDOR_SALIDA = os.environ.get("BLOB_SALIDA", "salida")
DOCINTEL_ENDPOINT = os.environ.get("DOCINTEL_ENDPOINT", "").rstrip("/")
# Modelo de lenguaje. Azure for Students no permite Azure OpenAI, así que por defecto se usa la
# API de Gemini con su interfaz compatible con OpenAI. Si hay OPENAI_ENDPOINT, se usa Azure OpenAI.
OPENAI_ENDPOINT = os.environ.get("OPENAI_ENDPOINT", "").rstrip("/")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL") or (
    f"{OPENAI_ENDPOINT}/openai/v1/" if OPENAI_ENDPOINT else "https://generativelanguage.googleapis.com/v1beta/openai/")
LLM_MODELO = os.environ.get("LLM_MODELO") or os.environ.get("OPENAI_DEPLOYMENT", "gemini-3.8-flash")
OPENAI_MODELO = os.environ.get("OPENAI_MODELO", LLM_MODELO)  # nombre que se muestra
# «gemini»: API propia de Gemini (acepta las claves nuevas «AQ.»); otro valor: interfaz de OpenAI
LLM_TIPO = os.environ.get("LLM_TIPO", "openai")
# Si el modelo principal está saturado (503), se prueban estos en orden
LLM_RESPALDO = os.environ.get("LLM_RESPALDO", "gemini-3.8-flash gemini-3.7-flash gemini-3.6-flash").split()
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
COSMOS_DB = os.environ.get("COSMOS_DB", "accesigob")
# Base de datos: Cosmos DB si está configurado; si no, Table Storage en la misma cuenta de almacenamiento
USA_COSMOS = bool(os.environ.get("COSMOS_ENDPOINT"))
NOMBRE_BASE = "Cosmos DB" if USA_COSMOS else "Table Storage"

MAX_BYTES = 25 * 1024 * 1024
TIPOS = {"application/pdf": "pdf", "image/jpeg": "imagen", "image/png": "imagen"}
EXTENSIONES = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}


class ErrorUsuario(Exception):
    """Error que se puede explicar a quien subió el archivo."""


# ---------------------------------------------------------------------------
# Clientes (uno por proceso)
# ---------------------------------------------------------------------------
_c = {}


def _cli(nombre):
    if nombre not in _c:
        if nombre == "blob":
            _c[nombre] = BlobServiceClient.from_connection_string(os.environ["AZURE_STORAGE_CONNECTION_STRING"])
        elif nombre == "tablas":
            _c[nombre] = TableServiceClient.from_connection_string(os.environ["AZURE_STORAGE_CONNECTION_STRING"])
        elif nombre == "cosmos":
            _c[nombre] = CosmosClient(os.environ["COSMOS_ENDPOINT"], credential=os.environ["COSMOS_KEY"]) \
                .get_database_client(COSMOS_DB)
    return _c[nombre]


def _coleccion(nombre: str):
    return _cli("cosmos").get_container_client(nombre)


def _tabla(nombre: str):
    return _cli("tablas").get_table_client(nombre)


def guardar(coleccion: str, registro: dict):
    """Guarda un registro en Cosmos DB o, si no hay Cosmos, en Table Storage."""
    if USA_COSMOS:
        _coleccion(coleccion).upsert_item(registro)
        return
    # Table Storage solo guarda valores simples: el registro va como JSON
    _tabla(coleccion).upsert_entity({
        "PartitionKey": coleccion,
        "RowKey": registro["id"],
        "creado": registro.get("creado", ""),
        "registro": json.dumps(registro, ensure_ascii=False),
    })


def _leer_tabla(coleccion: str, doc_id: str) -> dict | None:
    try:
        entidad = _tabla(coleccion).get_entity(partition_key=coleccion, row_key=doc_id)
    except ResourceNotFoundError:
        return None
    return json.loads(entidad["registro"])


def tipo_mime(nombre: str, mime: str | None) -> str:
    if mime in TIPOS:
        return mime
    ext = os.path.splitext(nombre.lower())[1]
    if ext in EXTENSIONES:
        return EXTENSIONES[ext]
    raise ErrorUsuario("Ese tipo de archivo no se puede procesar. Sube un PDF, JPG o PNG.")


# ---------------------------------------------------------------------------
# 1. Lectura con Document Intelligence (modelo «prebuilt-read»: PDF e imágenes)
# ---------------------------------------------------------------------------
def leer_documento(contenido: bytes, mime: str) -> tuple[str, int]:
    clave = {"Ocp-Apim-Subscription-Key": os.environ["DOCINTEL_KEY"]}
    url = f"{DOCINTEL_ENDPOINT}/documentintelligence/documentModels/prebuilt-read:analyze?api-version=2024-11-30"
    r = requests.post(url, data=contenido, headers={**clave, "Content-Type": mime}, timeout=60)
    if r.status_code == 400:
        log.warning("Document Intelligence rechazó el archivo: %s", r.text[:300])
        raise ErrorUsuario("No pudimos leer el archivo. Revisa que no esté dañado ni protegido con contraseña.")
    r.raise_for_status()
    operacion = r.headers["Operation-Location"]

    espera = 0.6
    for _ in range(120):
        time.sleep(espera)
        estado = requests.get(operacion, headers=clave, timeout=30).json()
        if estado.get("status") == "succeeded":
            resultado = estado.get("analyzeResult", {})
            return resultado.get("content", ""), len(resultado.get("pages", []))
        if estado.get("status") == "failed":
            raise RuntimeError(f"Document Intelligence: {estado.get('error')}")
        espera = min(espera * 1.4, 3)
    raise RuntimeError("Document Intelligence tardó demasiado")


# ---------------------------------------------------------------------------
# 2. Lenguaje claro con Azure OpenAI (salida estructurada)
# ---------------------------------------------------------------------------
class Dato(BaseModel):
    etiqueta: str = Field(description="Pregunta corta, p. ej. Cuándo, Dónde, Cuánto cuesta, Qué llevar")
    texto: str


class VersionClara(BaseModel):
    titulo: str = Field(description="Máximo 8 palabras")
    frase_principal: str = Field(description="Lo más importante, en una sola oración")
    datos: list[Dato]
    pasos: list[str]
    texto_alternativo: str
    resumen_audio: str
    dudas: list[str]


INSTRUCCIONES = """Eres redactor de lenguaje claro en un municipio de México. Reescribes avisos y
trámites oficiales para personas con discapacidad visual, que los escucharán en audio
o con lector de pantalla.

Reglas:
- Usa solo la información del documento. No inventes fechas, montos, requisitos, horarios
  ni lugares. Si falta algo importante para hacer el trámite, escríbelo en "dudas".
- Habla de tú, con respeto. Oraciones de máximo 20 palabras, voz activa y palabras comunes.
  Explica las siglas la primera vez.
- "frase_principal": lo más importante en una oración.
- "datos": de 2 a 6 pares (Cuándo, Dónde, Cuánto cuesta, Quién puede, Qué llevar...).
- "pasos": solo si el documento describe un trámite con pasos; si no, lista vacía.
- "texto_alternativo": si recibes una imagen, descríbela en una o dos oraciones como
  texto alternativo (qué es y qué dice). Si no hay imagen, cadena vacía.
- "resumen_audio": de 60 a 130 palabras para escucharse de corrido. Sin viñetas ni
  símbolos: escribe "por ciento" en vez de "%", "pesos" en vez de "$", y las horas como
  "de 9 de la mañana a 3 de la tarde".
- "titulo": máximo 8 palabras.
"""


def _esquema_estricto(nodo):
    """Salida estructurada «strict»: todos los campos obligatorios y sin campos extra."""
    if isinstance(nodo, dict):
        if nodo.get("type") == "object" and "properties" in nodo:
            nodo["additionalProperties"] = False
            nodo["required"] = list(nodo["properties"].keys())
        for valor in nodo.values():
            _esquema_estricto(valor)
    elif isinstance(nodo, list):
        for valor in nodo:
            _esquema_estricto(valor)
    return nodo


def _chat(cuerpo: dict) -> requests.Response:
    """Llama directo a la API de chat (Gemini o Azure OpenAI) y devuelve la respuesta HTTP."""
    clave = os.environ.get("LLM_KEY") or os.environ.get("OPENAI_KEY", "")
    encabezados = {"Authorization": f"Bearer {clave}", "Content-Type": "application/json", "Accept": "application/json"}
    if OPENAI_ENDPOINT:
        encabezados["api-key"] = clave
    # Sin seguir redirecciones: una redirección convertiría la petición en otra cosa
    return requests.post(f"{LLM_BASE_URL.rstrip('/')}/chat/completions", json=cuerpo, headers=encabezados,
                         timeout=180, allow_redirects=False)


def _contenido(respuesta: requests.Response) -> str:
    try:
        datos = respuesta.json()
        texto = datos["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise RuntimeError(f"Respuesta inesperada del modelo: {respuesta.text[:500]}") from e
    texto = texto.strip()
    if texto.startswith("```"):  # por si el modelo envuelve el JSON en un bloque de código
        texto = texto.strip("`").removeprefix("json").strip()
    return texto


def _gemini(cuerpo: dict) -> requests.Response:
    """Llama a Gemini; si un modelo está saturado, reintenta y pasa al siguiente modelo de respaldo."""
    modelos = [LLM_MODELO] + [m for m in LLM_RESPALDO if m != LLM_MODELO]
    r = None
    for modelo in modelos:
        for intento in range(2):
            r = requests.post(f"{GEMINI_URL}/{modelo}:generateContent", json=cuerpo, timeout=180,
                              headers={"x-goog-api-key": os.environ.get("LLM_KEY", ""), "Content-Type": "application/json"},
                              allow_redirects=False)
            if r.status_code not in (500, 503):
                return r
            log.warning("Gemini %s saturado (%s), intento %s", modelo, r.status_code, intento + 1)
            time.sleep(2 + 3 * intento)
    return r


def _texto_gemini(respuesta: requests.Response) -> str:
    try:
        partes = respuesta.json()["candidates"][0]["content"]["parts"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise RuntimeError(f"Respuesta inesperada de Gemini: {respuesta.text[:500]}") from e
    texto = "".join(p.get("text", "") for p in partes if not p.get("thought")).strip()
    if texto.startswith("```"):
        texto = texto.strip("`").removeprefix("json").strip()
    return texto


def simplificar_gemini(texto: str, imagen: bytes | None, mime: str) -> VersionClara:
    partes = [{"text": f"Texto extraído del documento:\n\"\"\"\n{texto[:12000]}\n\"\"\""}]
    if imagen:
        partes.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(imagen).decode()}})
    esquema = VersionClara.model_json_schema()
    cuerpo = {
        "systemInstruction": {"parts": [{"text": INSTRUCCIONES}]},
        "contents": [{"role": "user", "parts": partes}],
        "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": esquema},
    }
    r = _gemini(cuerpo)
    if r.status_code == 400 and "key" not in r.text.lower():
        # Respaldo: JSON simple, con el esquema en las instrucciones
        log.warning("Gemini no aceptó el esquema JSON; se usa JSON simple: %s", r.text[:300])
        cuerpo["generationConfig"] = {"responseMimeType": "application/json"}
        cuerpo["systemInstruction"]["parts"][0]["text"] = (
            f"{INSTRUCCIONES}\nResponde solo con un objeto JSON que cumpla este esquema:\n{json.dumps(esquema, ensure_ascii=False)}")
        r = _gemini(cuerpo)
    if r.status_code == 429:
        raise ErrorUsuario("Se alcanzó el límite gratuito del modelo de lenguaje. Espera un minuto e intenta de nuevo.")
    if r.status_code in (500, 503):
        raise ErrorUsuario("El modelo de lenguaje está muy ocupado en este momento. Intenta de nuevo en unos minutos.")
    if r.status_code >= 300:
        raise RuntimeError(f"Gemini respondió {r.status_code}: {r.text[:500]}")
    return VersionClara.model_validate_json(_texto_gemini(r))


def simplificar(texto: str, imagen: bytes | None, mime: str) -> VersionClara:
    if LLM_TIPO == "gemini":
        return simplificar_gemini(texto, imagen, mime)
    contenido = [{"type": "text", "text": f"Texto extraído del documento:\n\"\"\"\n{texto[:12000]}\n\"\"\""}]
    if imagen:
        datos = base64.b64encode(imagen).decode()
        contenido.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{datos}"}})
    esquema = _esquema_estricto(VersionClara.model_json_schema())
    mensajes = [{"role": "system", "content": INSTRUCCIONES}, {"role": "user", "content": contenido}]

    # 1) Salida estructurada con esquema JSON
    r = _chat({"model": LLM_MODELO, "messages": mensajes,
               "response_format": {"type": "json_schema",
                                   "json_schema": {"name": "version_clara", "strict": True, "schema": esquema}}})
    if r.status_code == 400:
        # 2) Respaldo: JSON simple, con el esquema en las instrucciones
        log.warning("El modelo no aceptó el esquema JSON; se usa JSON simple: %s", r.text[:300])
        mensajes[0] = {"role": "system", "content": f"{INSTRUCCIONES}\nResponde solo con un objeto JSON que cumpla este esquema:\n"
                                                    f"{json.dumps(esquema, ensure_ascii=False)}"}
        r = _chat({"model": LLM_MODELO, "messages": mensajes, "response_format": {"type": "json_object"}})
    if r.status_code == 429:
        raise ErrorUsuario("Se alcanzó el límite gratuito del modelo de lenguaje. Espera un minuto e intenta de nuevo.")
    if r.status_code == 413:
        raise ErrorUsuario("El documento es demasiado largo para el modelo gratuito. Prueba con uno más corto.")
    if r.status_code >= 300:
        raise RuntimeError(f"Modelo de lenguaje respondió {r.status_code}: {r.text[:500]}")
    return VersionClara.model_validate_json(_contenido(r))


# ---------------------------------------------------------------------------
# Flujo completo
# ---------------------------------------------------------------------------
def id_para_objeto(contenedor: str, nombre: str, version: str) -> str:
    """Mismo archivo => mismo id, así un evento repetido no se procesa dos veces."""
    return hashlib.sha1(f"{contenedor}/{nombre}#{version}".encode()).hexdigest()[:12]


def ya_procesado(doc_id: str) -> bool:
    return obtener(doc_id) is not None


def procesar(contenido: bytes, nombre: str, mime: str | None, origen: str,
             ruta: str | None = None, doc_id: str | None = None) -> dict:
    etapa = {"actual": "storage"}
    try:
        return _procesar(contenido, nombre, mime, origen, ruta, doc_id, etapa)
    except Exception as e:
        e.etapa = etapa["actual"]  # la página marca ese paso como fallido
        raise


def _procesar(contenido, nombre, mime, origen, ruta, doc_id, etapa):
    inicio = time.perf_counter()
    tiempos: dict[str, int] = {}

    def medir(clave, t0):
        tiempos[clave] = int((time.perf_counter() - t0) * 1000)

    if len(contenido) > MAX_BYTES:
        raise ErrorUsuario("El archivo pesa más de 25 MB. Sube uno más ligero.")
    mime = tipo_mime(nombre, mime)
    tipo = TIPOS[mime]
    doc_id = doc_id or uuid.uuid4().hex[:12]
    nombre_corto = os.path.basename(nombre)

    # Blob Storage: guardar el original (si llegó por la página)
    t0 = time.perf_counter()
    if ruta is None:
        ruta_blob = f"web/{doc_id}/{nombre_corto}"
        _cli("blob").get_blob_client(CONTENEDOR_ENTRADA, ruta_blob).upload_blob(
            contenido, overwrite=True, content_settings=ContentSettings(content_type=mime),
            metadata={"origen": "web"})
        ruta = f"{CONTENEDOR_ENTRADA}/{ruta_blob}"
    medir("storage", t0)

    # Document Intelligence
    etapa["actual"] = "lectura"
    t0 = time.perf_counter()
    texto, paginas = leer_documento(contenido, mime)
    medir("lectura", t0)
    if tipo == "pdf" and not texto.strip():
        raise ErrorUsuario("No encontramos texto en el PDF. Revisa que la página no esté en blanco.")

    # Azure OpenAI
    etapa["actual"] = "ia"
    t0 = time.perf_counter()
    clara = simplificar(texto, contenido if tipo == "imagen" else None, mime)
    medir("ia", t0)

    # Azure AI Speech
    etapa["actual"] = "voz"
    t0 = time.perf_counter()
    mp3, marcas, texto_audio = tts.sintetizar(clara.resumen_audio)
    _cli("blob").get_blob_client(CONTENEDOR_SALIDA, f"{doc_id}/audio.mp3").upload_blob(
        mp3, overwrite=True, content_settings=ContentSettings(content_type="audio/mpeg"))
    medir("voz", t0)

    texto_claro = " ".join([clara.frase_principal]
                           + [f"{d.etiqueta}: {d.texto}." for d in clara.datos]
                           + clara.pasos)
    leg_antes = legibilidad.fernandez_huerta(texto) if texto.strip() else None
    leg_despues = legibilidad.fernandez_huerta(texto_claro)
    creado = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    registro = {
        "id": doc_id,
        "nombre": nombre_corto,
        "tipo": tipo,
        "origen": origen,
        "creado": creado,
        "estado": "pendiente_revision",
        "paginas": paginas,
        "titulo": clara.titulo,
        "frase_principal": clara.frase_principal,
        "datos": [d.model_dump() for d in clara.datos],
        "pasos": clara.pasos,
        "texto_alternativo": clara.texto_alternativo,
        "dudas": clara.dudas,
        "legibilidad": {
            "antes": leg_antes,
            "despues": leg_despues,
            "nivel_antes": legibilidad.nivel(leg_antes) if leg_antes is not None else None,
            "nivel_despues": legibilidad.nivel(leg_despues),
        },
        "audio": {"ruta": f"{CONTENEDOR_SALIDA}/{doc_id}/audio.mp3", "texto": texto_audio, "marcas": marcas},
        "original": ruta,
        "texto_extraido": texto[:20000] if USA_COSMOS else "",
        "modelo": OPENAI_MODELO,
        "voz": tts.VOZ_PREDETERMINADA,
    }

    # Cosmos DB: resultado y métricas
    etapa["actual"] = "guardado"
    t0 = time.perf_counter()
    total_ms = int((time.perf_counter() - inicio) * 1000)
    try:
        guardar("metricas", {
            "id": doc_id, "creado": creado, "origen": origen, "tipo": tipo, "paginas": paginas,
            "legibilidad_antes": leg_antes, "legibilidad_despues": leg_despues,
            "palabras_antes": len(texto.split()), "palabras_despues": len(texto_claro.split()),
            "duracion_ms": total_ms, "modelo": OPENAI_MODELO,
        })
    except Exception:  # las métricas no deben tumbar el flujo
        log.exception("No se guardaron las métricas")
    medir("guardado", t0)

    # App Service: el resto del tiempo es la orquestación propia del servicio
    total_ms = int((time.perf_counter() - inicio) * 1000)
    tiempos["run"] = max(1, total_ms - sum(tiempos.values()))
    tiempos["total"] = total_ms
    registro["tiempos_ms"] = tiempos
    if not USA_COSMOS:  # el texto completo va a Blob Storage, no cabe en una fila de tabla
        _cli("blob").get_blob_client(CONTENEDOR_SALIDA, f"{doc_id}/texto.txt").upload_blob(
            texto.encode("utf-8"), overwrite=True, content_settings=ContentSettings(content_type="text/plain; charset=utf-8"))
    guardar("documentos", registro)
    return registro


# ---------------------------------------------------------------------------
# Consultas para la página
# ---------------------------------------------------------------------------
CAMPOS_PUBLICOS = ("id", "nombre", "tipo", "origen", "creado", "estado", "paginas", "titulo",
                   "frase_principal", "datos", "pasos", "texto_alternativo", "dudas",
                   "legibilidad", "tiempos_ms", "modelo")


def publico(registro: dict) -> dict:
    salida = {k: registro.get(k) for k in CAMPOS_PUBLICOS}
    audio = registro.get("audio") or {}
    salida["audio"] = {"url": f"/api/audio/{registro['id']}", "texto": audio.get("texto", ""),
                       "marcas": audio.get("marcas", [])}
    return salida


def obtener(doc_id: str) -> dict | None:
    if not USA_COSMOS:
        return _leer_tabla("documentos", doc_id)
    try:
        return _coleccion("documentos").read_item(item=doc_id, partition_key=doc_id)
    except CosmosResourceNotFoundError:
        return None


def recientes(limite: int = 8) -> list[dict]:
    if not USA_COSMOS:
        filas = _tabla("documentos").query_entities("PartitionKey eq 'documentos'", select=["creado", "registro"])
        ordenadas = sorted(filas, key=lambda f: f.get("creado", ""), reverse=True)[: int(limite)]
        return [publico(json.loads(f["registro"])) for f in ordenadas]
    consulta = f"SELECT TOP {int(limite)} * FROM c ORDER BY c.creado DESC"
    items = _coleccion("documentos").query_items(consulta, enable_cross_partition_query=True)
    return [publico(i) for i in items]


def descargar_audio(doc_id: str) -> bytes:
    return _cli("blob").get_blob_client(CONTENEDOR_SALIDA, f"{doc_id}/audio.mp3").download_blob().readall()


def descargar_entrada(nombre: str) -> tuple[bytes, str | None]:
    blob = _cli("blob").get_blob_client(CONTENEDOR_ENTRADA, nombre)
    try:
        props = blob.get_blob_properties()
    except ResourceNotFoundError as e:
        raise FileNotFoundError(nombre) from e
    if props.size > MAX_BYTES:
        raise ErrorUsuario("El archivo pesa más de 25 MB.")
    return blob.download_blob().readall(), props.content_settings.content_type
