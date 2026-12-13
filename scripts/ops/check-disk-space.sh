#!/usr/bin/env bash
# Alerta de disco de la VM (propuesta: encajar en cron del host + aviso).
#
# Contexto (medido 5-nov-2026): el disco llego al 90% sin que nadie lo viera
# (15-21 GB libres). Este chequeo sale con codigo 1 si el uso supera el
# umbral (85% por defecto) e imprime la linea para que un cron la mande por
# el canal de alertas. No borra nada.
#
# Uso: ./scripts/ops/check-disk-space.sh [UMBRAL_PCT] [RUTA]  (defecto 85 y /)
# Tambien vigila inodos: un disco al 60% con inodos al 100% no escribe
# nada y el chequeo de bytes lo daba por sano.
# Cron sugerido (host): */30 * * * * /ruta/check-disk-space.sh || avisar
set -euo pipefail

UMBRAL="${1:-85}"
RUTA="${2:-/}"
case "${UMBRAL}" in ''|*[!0-9]*) echo "El umbral debe ser un numero (p. ej. 85)"; exit 2;; esac
# Un umbral >100 nunca alerta y uno de 0 alerta siempre: ambos son un
# error de configuracion, no un chequeo valido.
if [ "${UMBRAL}" -lt 1 ] || [ "${UMBRAL}" -gt 100 ]; then
  echo "El umbral debe estar entre 1 y 100 (p. ej. 85)"; exit 2
fi
[ -d "${RUTA}" ] || { echo "La ruta no existe o no es un directorio: ${RUTA}"; exit 2; }

USO=$(df -P "${RUTA}" | awk 'NR==2 {gsub(/%/,"",$5); print $5}')
INODOS=$(df -Pi "${RUTA}" | awk 'NR==2 {gsub(/%/,"",$5); print $5}')
LIBRE=$(df -h "${RUTA}" | awk 'NR==2 {print $4}')
case "${USO}" in ''|*[!0-9]*) echo "[disk] ALERTA: no se pudo medir el uso de ${RUTA}"; exit 1;; esac
case "${INODOS}" in ''|*[!0-9-]*) INODOS=0;; esac
if [ "${USO}" -ge "${UMBRAL}" ] || [ "${INODOS}" -ge "${UMBRAL}" ]; then
  echo "[disk] ALERTA: ${RUTA} al ${USO}% (inodos ${INODOS}%, umbral ${UMBRAL}%), libres ${LIBRE}. Candidatos: volumenes de verificacion huerfanos, bloat postgres, imagenes dangling, dumps sin verificar."
  exit 1
fi
echo "[disk] OK: ${RUTA} al ${USO}% (inodos ${INODOS}%, umbral ${UMBRAL}%), libres ${LIBRE}"
