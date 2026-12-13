#!/usr/bin/env bash
# Retencion segura de imagenes de despliegue (fiabilidad r18).
#
# Motivo (medido 2026-12-13, A28): tras el deploy el disco quedo en 35 G
# libres (82 %), bajo el umbral de 45 G del runbook, con imagenes
# cavaai-backend de 4,82 GB por version acumulandose sin retencion.
# La regla standing era "no borrar imagenes sin confirmar": este script
# es la confirmacion mecanica, con dry-run por defecto.
#
# Uso:
#   scripts/ops/prune-old-deploy-images.sh            # dry-run (defecto)
#   scripts/ops/prune-old-deploy-images.sh --apply    # borra de verdad
#   KEEP=3 MIN_AGE_H=72 scripts/ops/prune-old-deploy-images.sh --apply
#
# Contrato de seguridad (fail-closed):
#   - Solo tags main-<sha> de cavaai-backend/cavaai-frontend. Nunca bases
#     (python/node), gate, trivy ni imagenes de infraestructura.
#   - Conserva las KEEP (defecto 2) mas recientes por repo: produccion y
#     el rollback inmediato.
#   - Nunca borra una imagen en uso por cualquier contenedor (running o
#     parado: los -old son el rollback rapido) ni la que apunta :prod.
#   - Solo imagenes creadas hace mas de MIN_AGE_H horas (defecto 48).
#   - docker rmi sin -f: si docker se niega, se declara y se sigue.
#   - Si docker no responde, ERROR exit 1: no medir no es estar limpio.
set -euo pipefail

MODE="${1:---dry-run}"
case "$MODE" in --dry-run|--apply) ;; *) echo "uso: $0 [--dry-run|--apply]"; exit 2;; esac
KEEP="${KEEP:-2}"
MIN_AGE_H="${MIN_AGE_H:-48}"
case "$KEEP" in ''|*[!0-9]*) echo "KEEP debe ser un entero"; exit 2;; esac
case "$MIN_AGE_H" in ''|*[!0-9]*) echo "MIN_AGE_H debe ser un entero de horas"; exit 2;; esac
command -v docker >/dev/null || { echo "[prune-images] ERROR: no hay docker en PATH"; exit 1; }

images="$(docker images --format '{{.Repository}}:{{.Tag}} {{.ID}}')" \
  || { echo "[prune-images] ERROR: docker images no responde (no se pudo medir)"; exit 1; }
# IDs en uso por contenedores (cualquier estado) y destino de :prod.
in_use=" $(docker ps -aq | xargs -r docker inspect --format '{{.Image}}' 2>/dev/null | tr '\n' ' ')"
prod_ids=" "
for repo in cavaai-backend cavaai-frontend; do
  pid="$(docker image inspect "${repo}:prod" --format '{{.Id}}' 2>/dev/null || true)"
  [[ -n "$pid" ]] && prod_ids+="${pid#sha256:} "
done

now="$(date +%s)"
declare -A seen=()
candidates=0
removed=0
while read -r ref id; do
  [[ -n "$ref" ]] || continue
  repo="${ref%:*}"; tag="${ref##*:}"
  [[ "$repo" == "cavaai-backend" || "$repo" == "cavaai-frontend" ]] || continue
  [[ "$tag" =~ ^main-[0-9a-f]+$ ]] || continue
  # docker images ordena de mas reciente a mas antigua: las KEEP primeras
  # por repo se conservan siempre (produccion + rollback).
  seen["$repo"]=$(( ${seen["$repo"]:-0} + 1 ))
  (( seen["$repo"] > KEEP )) || continue
  short_id="${id#sha256:}"
  if [[ "$in_use" == *" $short_id"* || "$in_use" == *" sha256:$short_id"* ]]; then
    echo "[prune-images] salto $ref: en uso por un contenedor"; continue
  fi
  if [[ "$prod_ids" == *" $short_id"* ]]; then
    echo "[prune-images] salto $ref: es el destino de :prod"; continue
  fi
  created="$(docker image inspect "$ref" --format '{{.Created}}' 2>/dev/null || echo '')"
  created_epoch="$(date -d "$created" +%s 2>/dev/null || echo 0)"
  (( created_epoch > 0 )) || { echo "[prune-images] salto $ref: Created no interpretable"; continue; }
  age_h=$(( (now - created_epoch) / 3600 ))
  (( age_h >= MIN_AGE_H )) || continue
  candidates=$((candidates + 1))
  if [[ "$MODE" == "--apply" ]]; then
    if docker rmi "$ref" >/dev/null 2>&1; then
      removed=$((removed + 1))
      echo "[prune-images] borrada $ref (creada hace ${age_h} h)"
    else
      echo "[prune-images] docker se nego a borrar $ref; queda intacta"
    fi
  else
    echo "[prune-images] candidata $ref (creada hace ${age_h} h); --apply para borrar"
  fi
done <<< "$images"

echo "[prune-images] candidatas=${candidates} borradas=${removed} modo=${MODE} keep=${KEEP} min_age_h=${MIN_AGE_H}"
