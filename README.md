# AccesiGob en Azure

Portal municipal que convierte PDF escaneados, carteles en imagen y textos jurídicos en
**lenguaje claro y audio** para personas con discapacidad visual. Cuando la página se
sirve desde App Service, subir un archivo ejecuta el flujo real en Azure.

```
                     ┌──────────── App Service: aplicación «accesigob» ────────────┐
 Página ─ POST ────► │ /api/procesar                                                │
                     │   Blob Storage           guarda el original («entrada»)     │
 Personal deja un    │   Document Intelligence  lee el texto del PDF o la imagen   │
 archivo en          │   API de Gemini          lenguaje claro y texto alternativo  │
 «entrada» ─► Event  │   Azure AI Speech        MP3 con voz de español de México    │
 Grid ─► /eventos ─► │   Table Storage          resultado (por revisar) y métricas  │
                     └──────────────────────────────────────────────────────────────┘
```

## Desplegar (desde Azure Cloud Shell, Bash)

1. Sube `accesigob-azure.zip` con **Administrar archivos → Cargar**.
2. Corre:
   ```bash
   unzip -o accesigob-azure.zip && cd accesigob-azure
   chmod +x infra/*.sh
   export CODIGO_ACCESO="elige-una-clave"
   export GEMINI_API_KEY="..."            # clave gratuita de https://aistudio.google.com/apikey
   ./infra/desplegar.sh
   ```
   Tarda de 15 a 25 minutos la primera vez. Al final muestra la URL de la página.

Si Cloud Shell se desconecta, vuelve a entrar, repite el `cd`, los dos `export` y el script:
continúa donde se quedó. **Pon siempre los `export` antes de correrlo**, o la página dejará
de pedir el código de acceso y el script no encontrará la clave de Gemini.

| Variable opcional | Predeterminado | Para qué |
|---|---|---|
| `REGION` | `canadacentral` | Debe ser una de las regiones que permite tu suscripción |
| `PLAN_SKU` | `F1` (gratis) | Usa `B1` si el plan gratuito se queda sin cuota diaria |
| `GEMINI_MODELOS` | `gemini-3.8-flash gemini-3.7-flash gemini-3.6-flash gemini-2.5-flash` | Se usa el primero que responda |
| `SPEECH_VOZ` | `es-MX-DaliaNeural` | Otra opción: `es-MX-JorgeNeural` |

## Probar

- **Página:** abre la URL, escribe tu código de acceso y usa «Convocatoria de becas (PDF)».
- **Por eventos:** el script imprime al final el comando para dejar un archivo en el
  contenedor «entrada». Aparece en «Procesados recientemente».
- **Métricas:** en el portal, abre la cuenta de almacenamiento → **Explorador de
  almacenamiento** → **Tablas** → `metricas`. Cada fila trae la legibilidad antes y
  después, las palabras y el tiempo total.

## Costos

Con el uso de una demostración el gasto es de centavos, y sale de tus créditos de
Azure for Students: App Service F1 no cobra, Table Storage cuesta centavos, Speech
tiene una cuota gratuita mensual y Document Intelligence cobra por página. La API de Gemini
es gratuita dentro de sus límites diarios.

## Al terminar

```bash
./infra/limpiar.sh
```

## Límites conocidos (para decirlos en la presentación)

- **Modelo de lenguaje:** Azure for Students no permite desplegar modelos de Azure OpenAI,
  así que se usa la API de Gemini con su interfaz compatible con OpenAI. Su nivel gratuito
  tiene límites por minuto y por día, y Google puede usar lo que se le envía para mejorar sus
  productos: no subas datos personales. En una suscripción de pago, sin clave de Gemini, el
  script usa Azure OpenAI y el código no cambia.
- **Base de datos:** se usa Azure Table Storage porque Cosmos DB no tenía cupo para
  cuentas de estudiante en las regiones permitidas. Con `export USAR_COSMOS=1` el script
  intenta Cosmos DB y el código lo usa sin cambios.
- **Revisión humana:** cada resultado se guarda como «pendiente de revisión», pero aún no
  hay pantalla para que el personal lo corrija y apruebe.
- **Claves:** las claves de los servicios están en la configuración de App Service. En
  producción irían en Key Vault, con identidades administradas.
- **Acceso:** el código de acceso es una protección mínima para la demostración.
- **Resaltado de palabras:** con la API REST de Speech, la página estima en qué palabra va
  el audio según su duración; es aproximado.
- **Plan gratuito:** F1 da 60 minutos de CPU al día y la aplicación se duerme sin uso; la
  primera petición después de un rato tarda más.
- **Datos personales:** no subas documentos reales con datos personales. Los originales se
  borran solos a los 30 días.

Proyecto final de Infraestructura en la Nube, UNAM FES Acatlán.
