#!/usr/bin/env bash
# =============================================================================
# Despliega AccesiGob completo en Azure, desde Azure Cloud Shell (Bash).
#
# Uso (dentro de la carpeta accesigob-azure):
#   export CODIGO_ACCESO="una-clave"         # pide un código para subir archivos
#   export GEMINI_API_KEY="..."              # modelo de lenguaje gratis con la API de Gemini
#   ./infra/desplegar.sh
#
# Opcional:
#   export REGION=canadacentral          # una de las regiones que permite tu suscripción
#   export PLAN_SKU=B1                   # si el plan gratuito F1 no está disponible
#
# Se puede correr varias veces: lo que ya existe no se vuelve a crear.
# Todo queda en el grupo de recursos «accesigob-rg»; para borrarlo: ./infra/limpiar.sh
# =============================================================================
set -euo pipefail

REGION="${REGION:-canadacentral}"
RG="accesigob-rg"
PLAN_SKU="${PLAN_SKU:-F1}"
CODIGO_ACCESO="${CODIGO_ACCESO:-}"
MODELOS="${OPENAI_MODELOS:-gpt-5.4-mini gpt-4.1-mini gpt-4o-mini}"
VOZ="${SPEECH_VOZ:-es-MX-DaliaNeural}"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"

paso() { printf '\n\033[1;33m%s\033[0m\n' "$*"; }
existe() { "$@" >/dev/null 2>&1; }

SUSCRIPCION=$(az account show --query id -o tsv)
SUF=$(echo -n "$SUSCRIPCION" | md5sum | cut -c1-6)
STORAGE="accesigob${SUF}"
DOCS="accesigob-docs-${SUF}"
OPENAI="accesigob-ia-${SUF}"
SPEECH="accesigob-voz-${SUF}"
COSMOS="${COSMOS_NOMBRE:-accesigob-db-${SUF}}"
PLAN="accesigob-plan"
APP="accesigob-${SUF}"

# -----------------------------------------------------------------------------
paso "1/9 Activando los servicios en tu suscripción"
for p in Microsoft.Web Microsoft.CognitiveServices Microsoft.DocumentDB Microsoft.EventGrid Microsoft.Storage; do
  az provider register --namespace "$p" >/dev/null
done
for p in Microsoft.Web Microsoft.CognitiveServices Microsoft.DocumentDB Microsoft.EventGrid Microsoft.Storage; do
  until [ "$(az provider show -n "$p" --query registrationState -o tsv)" = "Registered" ]; do
    echo "  esperando a $p…"; sleep 10
  done
done
az group create -n "$RG" -l "$REGION" -o none

# -----------------------------------------------------------------------------
paso "2/9 Blob Storage (contenedores «entrada» y «salida», privados)"
existe az storage account show -n "$STORAGE" -g "$RG" || \
  az storage account create -n "$STORAGE" -g "$RG" -l "$REGION" --sku Standard_LRS --kind StorageV2 \
    --allow-blob-public-access false --min-tls-version TLS1_2 -o none
CONEXION=$(az storage account show-connection-string -n "$STORAGE" -g "$RG" --query connectionString -o tsv)
for C in entrada salida; do
  az storage container create -n "$C" --connection-string "$CONEXION" -o none
done
# Los originales se borran solos a los 30 días
POLITICA="$(mktemp)"
cat > "$POLITICA" <<'JSON'
{"rules":[{"enabled":true,"name":"borrar-originales","type":"Lifecycle","definition":{
  "actions":{"baseBlob":{"delete":{"daysAfterModificationGreaterThan":30}}},
  "filters":{"blobTypes":["blockBlob"],"prefixMatch":["entrada/"]}}}]}
JSON
az storage account management-policy create --account-name "$STORAGE" -g "$RG" --policy @"$POLITICA" -o none
rm -f "$POLITICA"

# -----------------------------------------------------------------------------
paso "3/9 Document Intelligence"
existe az cognitiveservices account show -n "$DOCS" -g "$RG" || \
  az cognitiveservices account create -n "$DOCS" -g "$RG" -l "$REGION" --kind FormRecognizer --sku S0 \
    --custom-domain "$DOCS" --yes -o none
DOCS_ENDPOINT=$(az cognitiveservices account show -n "$DOCS" -g "$RG" --query properties.endpoint -o tsv)
DOCS_KEY=$(az cognitiveservices account keys list -n "$DOCS" -g "$RG" --query key1 -o tsv)

# -----------------------------------------------------------------------------
paso "4/9 Modelo de lenguaje"
# Azure for Students no permite usar Azure OpenAI (y GitHub Models se retiró en 2026).
# Con GEMINI_API_KEY se usa la API de Gemini, que tiene nivel gratuito y la misma interfaz de OpenAI.
# Sin clave, se intenta Azure OpenAI (solo funciona en suscripciones de pago).
LLM_SETTINGS=()
if [ -n "${GITHUB_TOKEN:-}" ] && [ -z "${GEMINI_API_KEY:-}" ]; then
  echo "GitHub Models se retiró y ya no funciona. Crea una clave en https://aistudio.google.com/apikey y corre:"
  echo '  export GEMINI_API_KEY="tu-clave"   y vuelve a correr ./infra/desplegar.sh'
  exit 1
fi
if [ -n "${GEMINI_API_KEY:-}" ]; then
  # Se usa la API propia de Gemini: las claves nuevas «AQ.» no funcionan en la ruta compatible con OpenAI
  MODELO=""
  for m in ${GEMINI_MODELOS:-gemini-3.8-flash gemini-3.7-flash gemini-3.6-flash}; do
    echo "  probando $m en la API de Gemini…"
    for INTENTO in 1 2 3; do
      CODIGO=$(curl -s -o /tmp/prueba_modelo.json -w '%{http_code}' \
        "https://generativelanguage.googleapis.com/v1beta/models/$m:generateContent" \
        -H "x-goog-api-key: $GEMINI_API_KEY" -H "Content-Type: application/json" \
        -d '{"contents":[{"parts":[{"text":"Responde solo: hola"}]}]}')
      [ "$CODIGO" = "503" ] || break
      echo "    saturado, reintento en $((INTENTO * 10)) segundos…"; sleep $((INTENTO * 10))
    done
    # Revisar que de verdad respondió un modelo, no solo un código 200
    if [ "$CODIGO" = "200" ] && grep -q '"candidates"' /tmp/prueba_modelo.json; then MODELO="$m"; break; fi
    echo "    respondió $CODIGO: $(head -c 300 /tmp/prueba_modelo.json)"
    if grep -qi "API key not valid\|Invalid Auth key\|ACCESS_TOKEN_TYPE_UNSUPPORTED\|API_KEY_INVALID" /tmp/prueba_modelo.json; then
      echo "Google rechazó la clave de Gemini. Cópiala otra vez con el botón «Copiar clave» y vuelve a correr el script."
      exit 1
    fi
  done
  [ -z "$MODELO" ] && { echo "Ningún modelo de Gemini respondió. Revisa tu clave o intenta más tarde."; exit 1; }
  LLM_SETTINGS=(LLM_TIPO=gemini LLM_KEY="$GEMINI_API_KEY" LLM_MODELO="$MODELO" OPENAI_MODELO="$MODELO")
else
  existe az cognitiveservices account show -n "$OPENAI" -g "$RG" || \
    az cognitiveservices account create -n "$OPENAI" -g "$RG" -l "$REGION" --kind OpenAI --sku S0 \
      --custom-domain "$OPENAI" --yes -o none
  OPENAI_ENDPOINT=$(az cognitiveservices account show -n "$OPENAI" -g "$RG" --query properties.endpoint -o tsv)
  OPENAI_KEY=$(az cognitiveservices account keys list -n "$OPENAI" -g "$RG" --query key1 -o tsv)
  MODELO=$(az cognitiveservices account deployment show -n "$OPENAI" -g "$RG" --deployment-name texto-claro \
    --query properties.model.name -o tsv 2>/dev/null || true)
  if [ -z "$MODELO" ]; then
    for m in $MODELOS; do
      VERSION=$(az cognitiveservices model list -l "$REGION" \
        --query "[?kind=='OpenAI' && model.name=='$m' && length(model.skus[?name=='GlobalStandard']) > \`0\`].model.version" \
        -o tsv | sort | tail -1)
      [ -z "$VERSION" ] && continue
      for CAP in 20 5 1; do
        echo "  probando $m ($VERSION) con capacidad $CAP…"
        if az cognitiveservices account deployment create -n "$OPENAI" -g "$RG" --deployment-name texto-claro \
             --model-name "$m" --model-version "$VERSION" --model-format OpenAI \
             --sku-name GlobalStandard --sku-capacity "$CAP" -o none 2>/tmp/despliegue_modelo.log; then
          MODELO="$m"; break 2
        fi
      done
    done
  fi
  if [ -z "$MODELO" ]; then
    echo "Tu suscripción no permite desplegar modelos de Azure OpenAI. Último error:"; cat /tmp/despliegue_modelo.log
    echo "Usa la API de Gemini: crea una clave en https://aistudio.google.com/apikey y corre:"
    echo '  export GEMINI_API_KEY="tu-clave"   y vuelve a correr ./infra/desplegar.sh'
    exit 1
  fi
  LLM_SETTINGS=(OPENAI_ENDPOINT="$OPENAI_ENDPOINT" OPENAI_KEY="$OPENAI_KEY" OPENAI_DEPLOYMENT=texto-claro OPENAI_MODELO="$MODELO")
fi
echo "  modelo: $MODELO"

# -----------------------------------------------------------------------------
paso "5/9 Azure AI Speech"
if ! existe az cognitiveservices account show -n "$SPEECH" -g "$RG"; then
  az cognitiveservices account create -n "$SPEECH" -g "$RG" -l "$REGION" --kind SpeechServices --sku F0 --yes -o none \
    || az cognitiveservices account create -n "$SPEECH" -g "$RG" -l "$REGION" --kind SpeechServices --sku S0 --yes -o none
fi
SPEECH_KEY=$(az cognitiveservices account keys list -n "$SPEECH" -g "$RG" --query key1 -o tsv)

# -----------------------------------------------------------------------------
paso "6/9 Base de datos"
# Por defecto: Azure Table Storage, dentro de la misma cuenta de almacenamiento.
# Cosmos DB suele no tener cupo para cuentas de estudiante; para intentarlo: export USAR_COSMOS=1
BASE_SETTINGS=()
if [ "${USAR_COSMOS:-0}" = "1" ]; then
  if ! existe az cosmosdb show -n "$COSMOS" -g "$RG"; then
    az cosmosdb create -n "$COSMOS" -g "$RG" --locations regionName="${COSMOS_REGION:-$REGION}" failoverPriority=0 \
        --enable-free-tier true --default-consistency-level Session -o none \
      || az cosmosdb create -n "$COSMOS" -g "$RG" --locations regionName="${COSMOS_REGION:-$REGION}" failoverPriority=0 \
        --capabilities EnableServerless --default-consistency-level Session -o none
  fi
  if ! existe az cosmosdb sql database show -a "$COSMOS" -g "$RG" -n accesigob; then
    if [ "$(az cosmosdb show -n "$COSMOS" -g "$RG" --query enableFreeTier -o tsv)" = "true" ]; then
      az cosmosdb sql database create -a "$COSMOS" -g "$RG" -n accesigob --throughput 400 -o none
    else
      az cosmosdb sql database create -a "$COSMOS" -g "$RG" -n accesigob -o none
    fi
  fi
  for C in documentos metricas; do
    existe az cosmosdb sql container show -a "$COSMOS" -g "$RG" -d accesigob -n "$C" || \
      az cosmosdb sql container create -a "$COSMOS" -g "$RG" -d accesigob -n "$C" -p /id -o none
  done
  COSMOS_ENDPOINT=$(az cosmosdb show -n "$COSMOS" -g "$RG" --query documentEndpoint -o tsv)
  COSMOS_KEY=$(az cosmosdb keys list -n "$COSMOS" -g "$RG" --query primaryMasterKey -o tsv)
  BASE_SETTINGS=(COSMOS_ENDPOINT="$COSMOS_ENDPOINT" COSMOS_KEY="$COSMOS_KEY" COSMOS_DB=accesigob)
  echo "  base: Cosmos DB"
else
  for T in documentos metricas; do
    az storage table create -n "$T" --connection-string "$CONEXION" -o none
  done
  echo "  base: Table Storage (tablas «documentos» y «metricas»)"
fi

# -----------------------------------------------------------------------------
paso "7/9 Audios de los trámites de ejemplo con Azure AI Speech"
python3 -c "import requests" 2>/dev/null || python3 -m pip install --user -q requests
SPEECH_KEY="$SPEECH_KEY" SPEECH_REGION="$REGION" SPEECH_VOZ="$VOZ" \
  python3 "$RAIZ/herramientas/generar_audios.py"

# -----------------------------------------------------------------------------
paso "8/9 App Service: publicando la aplicación (5 a 8 minutos)"
if ! existe az appservice plan show -n "$PLAN" -g "$RG"; then
  az appservice plan create -n "$PLAN" -g "$RG" -l "$REGION" --is-linux --sku "$PLAN_SKU" -o none \
    || az appservice plan create -n "$PLAN" -g "$RG" -l "$REGION" --is-linux --sku B1 -o none
fi
existe az webapp show -n "$APP" -g "$RG" || \
  az webapp create -n "$APP" -g "$RG" -p "$PLAN" --runtime "PYTHON:3.12" -o none

CLAVE_EVENTOS=$(az webapp config appsettings list -n "$APP" -g "$RG" --query "[?name=='CLAVE_EVENTOS'].value" -o tsv)
[ -z "$CLAVE_EVENTOS" ] && CLAVE_EVENTOS=$(openssl rand -hex 16)

az webapp config appsettings set -n "$APP" -g "$RG" -o none --settings \
  SCM_DO_BUILD_DURING_DEPLOYMENT=true \
  AZURE_STORAGE_CONNECTION_STRING="$CONEXION" \
  DOCINTEL_ENDPOINT="$DOCS_ENDPOINT" DOCINTEL_KEY="$DOCS_KEY" \
  "${LLM_SETTINGS[@]}" \
  SPEECH_KEY="$SPEECH_KEY" SPEECH_REGION="$REGION" SPEECH_VOZ="$VOZ" \
  "${BASE_SETTINGS[@]}" \
  CODIGO_ACCESO="$CODIGO_ACCESO" CLAVE_EVENTOS="$CLAVE_EVENTOS"
az webapp config set -n "$APP" -g "$RG" -o none \
  --startup-file "gunicorn --bind=0.0.0.0 --timeout 600 --workers 1 --threads 8 main:app"

PAQUETE="$(mktemp -d)/app.zip"
(cd "$RAIZ/servicio" && zip -qr "$PAQUETE" . -x '__pycache__/*' '*.pyc')
az webapp deploy -n "$APP" -g "$RG" --src-path "$PAQUETE" --type zip -o none
URL="https://$(az webapp show -n "$APP" -g "$RG" --query defaultHostName -o tsv)"

echo "  esperando a que la aplicación arranque…"
for i in $(seq 1 40); do
  if curl -sf "$URL/api/salud" >/dev/null; then echo "  ¡arrancó!"; break; fi
  sleep 10
done

# -----------------------------------------------------------------------------
paso "9/9 Event Grid: procesar lo que llegue directo al contenedor «entrada»"
STORAGE_ID=$(az storage account show -n "$STORAGE" -g "$RG" --query id -o tsv)
existe az eventgrid system-topic show -n accesigob-blobs -g "$RG" || \
  az eventgrid system-topic create -n accesigob-blobs -g "$RG" -l "$REGION" \
    --topic-type microsoft.storage.storageaccounts --source "$STORAGE_ID" -o none
existe az eventgrid system-topic event-subscription show -n procesar-entrada -g "$RG" --system-topic-name accesigob-blobs || \
  az eventgrid system-topic event-subscription create -n procesar-entrada -g "$RG" \
    --system-topic-name accesigob-blobs \
    --endpoint "$URL/eventos?clave=$CLAVE_EVENTOS" --endpoint-type webhook \
    --included-event-types Microsoft.Storage.BlobCreated \
    --subject-begins-with /blobServices/default/containers/entrada/blobs/ -o none

cat <<FIN

  ✔ Listo

  Página:          $URL
  Modelo:          $MODELO
  Voz:             $VOZ
  Almacenamiento:  $STORAGE (contenedores «entrada» y «salida»)

  Prueba el flujo por eventos:
    az storage blob upload --connection-string "\$(az storage account show-connection-string -n $STORAGE -g $RG -o tsv)" \\
      -c entrada -n avisos/agua.jpg -f servicio/static/ejemplos/infografia_agua_noviembre.jpg
  En unos segundos aparece en «Procesados recientemente».

FIN
