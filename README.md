[README.md](https://github.com/user-attachments/files/35537365/README.md)
# AccesiGob

Proyecto final de Infraestructura en la Nube (UNAM FES Acatlán).

Muchos avisos de los municipios se publican como PDF escaneados o como fotos de carteles, y un lector de pantalla no los puede leer. AccesiGob recibe esos documentos, saca el texto, lo reescribe en lenguaje claro y genera un audio, para que una persona con discapacidad visual pueda enterarse del trámite sin pedirle ayuda a nadie.

**Demo:** https://accesigob-ffb2c4.azurewebsites.net
Para subir documentos, el código de acceso es `123`. Si la página tarda en abrir, es porque el plan gratuito de Azure la "duerme" cuando nadie la usa; espera unos 30 segundos.

## Cómo funciona

Cuando alguien sube un PDF o una imagen:

1. El archivo se guarda en **Blob Storage**.
2. **Document Intelligence** lee el texto, aunque el PDF sea una página escaneada.
3. Un modelo de lenguaje (la **API de Gemini**) lo reescribe en lenguaje claro: una frase principal, los datos importantes, los pasos y lo que el documento no aclara. Si es una imagen, también escribe su texto alternativo.
4. **Azure AI Speech** genera el audio con una voz de español de México.
5. El resultado y algunas métricas (por ejemplo, la legibilidad antes y después) se guardan en **Table Storage**.

Todo esto corre en una aplicación de Python (Flask) publicada en **App Service**. Además, si alguien del municipio deja un archivo directo en el almacenamiento, **Event Grid** avisa a la aplicación y se procesa solo.

El resultado se marca como borrador: la idea es que una persona del municipio lo revise antes de publicarlo.

## Accesibilidad

Estas son las cosas que cuidamos en la página:

- Alto contraste (amarillo sobre negro), modo oscuro y letra de hasta 150%. La página recuerda lo que elegiste.
- Lectura en voz alta, y mientras suena se resalta la palabra que se está escuchando.
- Se puede usar completa con el teclado. Hay atajos: Alt + L para escuchar, Esc para detener y Alt + C para el contraste.
- Revisamos el contraste de los colores: el texto llega a 7:1. Los colores que indican algo siempre van acompañados de una palabra, para que se entiendan con daltonismo.
- Usamos la tipografía Atkinson Hyperlegible, que hizo el Braille Institute para personas con baja visión.

No es una página auditada; la diseñamos siguiendo las pautas WCAG 2.2 AA, pero falta probarla con personas que usan lector de pantalla todos los días.

## Qué hay en el repositorio

```
servicio/       la aplicación (Flask) y la página
  static/       index.html, archivos de ejemplo y audios
herramientas/   scripts para generar los audios y los ejemplos
infra/          scripts para crear todo en Azure y para borrarlo
```

## Cómo desplegarlo

Lo hicimos desde Azure Cloud Shell (Bash), con una cuenta de Azure for Students:

```bash
cd accesigob-azure
chmod +x infra/*.sh
export CODIGO_ACCESO="tu-clave"
export GEMINI_API_KEY="tu-clave-de-gemini"   # se saca gratis en https://aistudio.google.com/apikey
./infra/desplegar.sh
```

El script crea todos los servicios y al final imprime la dirección de la página. Si se corta, se puede volver a correr y sigue donde se quedó. Para borrar todo: `./infra/limpiar.sh`.

## Problemas que tuvimos

Ninguno fue de código, sino de lo que permite una cuenta de estudiante. Los dejamos aquí por si a alguien le sirve:

- **Azure OpenAI no está disponible en Azure for Students.** Probamos GitHub Models, pero ya estaba retirado, así que terminamos usando la API de Gemini. El código también puede usar Azure OpenAI en una suscripción de pago.
- **Las claves nuevas de Gemini** (las que empiezan con `AQ.`) no funcionaban en la ruta compatible con OpenAI. Tuvimos que usar la API propia de Gemini.
- **Cosmos DB no tenía cupo** en las regiones que nos deja usar la suscripción. Lo cambiamos por Table Storage.
- **App Service tenía cupo cero en Canadá Central**, así que la aplicación quedó en Brasil Sur y el resto de los servicios en Canadá Central.
- **Azure for Students no deja construir contenedores** en la nube, por eso usamos App Service en lugar de Container Apps.
- **El plan gratuito de App Service** tiene 60 minutos de CPU al día y tarda en arrancar.

## Pendientes

- Una pantalla para que el personal del municipio revise y apruebe los textos.
- Probar la página con usuarios reales de lector de pantalla.
- Guardar las claves en Key Vault en lugar de la configuración de App Service.

El municipio, los trámites y los documentos de ejemplo son inventados. No subas documentos con datos personales.

## Equipo

Sam, Vale y Mau.
