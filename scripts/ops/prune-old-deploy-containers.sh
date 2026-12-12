#!/usr/bin/env bash
# Poda contenedores de despliegues anteriores ya parados (-old<timestamp>).
#
# Motivo (medido 2026-12-12, A19): cada deploy deja los contenedores
# anteriores renombrados como <nombre>-old<YYYYMMDDTHHMM> y nadie los
# retira: 69 contenedores en la VM, 38 parados, con el disco al 74 %.
# No ocupan mucho por si solos, pero tapan el inventario real (que esta
# vivo, que es resto) y retienen imagenes viejas contra el prune.
#
# Uso:
#   scripts/ops/prune-old-deploy-containers.sh            # dry-run (defecto)
#   scripts/ops/prune-old-deploy-containers.sh --apply    # borra de verdad
#   MIN_AGE_H=72 scripts/ops/prune-old-deploy-containers.sh --apply
#
# Contrato de seguridad (fail-closed):
#   - Solo nombres que terminan en -old<8 digitos>T<4 digitos> (el patron
#     exacto del deploy) y estado exited/dead. Nunca running/paused.
#   - Solo si terminaron hace mas de MIN_AGE_H horas (defecto 48): el
#     contenedor anterior inmediato es el rollback rapido del deploy.
#   - Nunca toca volumenes ni imagenes (docker rm sin -v); la poda de
#     imagenes es otra decision (docker system df la cuantifica).
#   - Si docker no responde, ERROR exit 1: no medir no es estar limpio.
set -euo pipefail

MODE="${1:---dry-run}"
case "$MODE" in --dry-run|--apply) ;; *) echo "uso: $0 [--dry-run|--apply]"; exit 2;; esac
MIN_AGE_H="${MIN_AGE_H:-48}"
case "$MIN_AGE_H" in ''|*[!0-9]*) echo "MIN_AGE_H debe ser un entero de horas"; exit 2;; esac
command -v docker >/dev/null || { echo "[prune-old] ERROR: no hay docker en PATH"; exit 1; }

now="$(date +%s)"
candidates=0
removed=0
names="$(docker ps -a --format '{{.Names}}')" \
  || { echo "[prune-old] ERROR: docker ps no responde (no se pudo medir)"; exit 1; }
# Nombre, estado y FinishedAt en una sola pasada de inspect por contenedor.
while IFS=' ' read -r name state finished; do
  [[ "$name" =~ -old[0-9]{8}T[0-9]{4}$ ]] || continue
  [[ "$state" == "exited" || "$state" == "dead" ]] || continue
  finished_epoch="$(date -d "$finished" +%s 2>/dev/null || echo 0)"
  (( finished_epoch > 0 )) || { echo "[prune-old] salto $name: FinishedAt no interpretable"; continue; }
  age_h=$(( (now - finished_epoch) / 3600 ))
  (( age_h >= MIN_AGE_H )) || continue
  candidates=$((candidates + 1))
  if [[ "$MODE" == "--apply" ]]; then
    docker rm "$name" >/dev/null
    removed=$((removed + 1))
    echo "[prune-old] borrado $name (parado hace ${age_h} h)"
  else
    echo "[prune-old] candidato $name (parado hace ${age_h} h); --apply para borrar"
  fi
done < <(
  printf '%s\n' "$names" | while read -r n; do
    [[ -n "$n" ]] || continue
    docker inspect "$n" --format '{{.Name}} {{.State.Status}} {{.State.FinishedAt}}' 2>/dev/null \
      | sed 's|^/||'
  done
)

echo "[prune-old] candidatos=${candidates} borrados=${removed} modo=${MODE} min_age_h=${MIN_AGE_H}"
