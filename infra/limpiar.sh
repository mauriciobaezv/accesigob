#!/usr/bin/env bash
# Borra todo lo que creó desplegar.sh (el grupo de recursos completo).
# Uso: ./infra/limpiar.sh
set -uo pipefail

read -r -p "Esto borra el grupo «accesigob-rg» con la aplicación, los archivos y la base de datos. ¿Continuar? (escribe si) " R
[ "$R" = "si" ] || { echo "Cancelado."; exit 1; }

az group delete -n accesigob-rg --yes
echo "Listo. Azure guarda los servicios de IA borrados 48 horas antes de eliminarlos por completo; no cobran en ese tiempo."
