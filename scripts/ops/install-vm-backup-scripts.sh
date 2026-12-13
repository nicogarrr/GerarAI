#!/usr/bin/env bash
# Instala (o audita) los scripts de backup del host desde el repo.
#
# Motivo (medido 2026-12-12, A19): la cadencia ligera diaria + estricta
# semanal de pg-daily-backup.sh (#8138) y el freshness con vigilancia de
# restauracion estricta estaban fusionados y desplegados, pero NO
# instalados en la VM: ~/cavaai-pgbackup.sh seguia siendo la version
# anterior (restauracion estricta de ~86 min cada noche, dos veces el
# 12-dic) y /usr/local/lib/gerarai-backup/check-backup-freshness.sh era
# la copia del 18-nov. El deploy de la app no toca scripts del host, asi
# que sin este instalador el repo y la VM divergen en silencio.
#
# Uso:
#   scripts/ops/install-vm-backup-scripts.sh --check    # solo lee; exit 1 si hay drift
#   scripts/ops/install-vm-backup-scripts.sh --install  # copia con .bak-<fecha> previo
#
# Destinos (sobreescribibles para tests):
#   PG_BACKUP_DEST      defecto $HOME/cavaai-pgbackup.sh
#   VM_BACKUP_LIB_DIR   defecto /usr/local/lib/gerarai-backup (requiere root/sudo)
#   SKIP_UNIT_GUARD=1   salta la guarda de units en marcha (solo tests)
#
# Seguridad: nunca imprime contenido de ficheros ni secretos; --install se
# niega si una unit de backup esta en marcha; cada fichero reemplazado se
# guarda como <destino>.bak-<UTC> (rollback = copiarlo de vuelta). No toca
# storage-backup.py (vive solo en la VM, root 0700) ni los timers.
set -euo pipefail

MODE="${1:---check}"
case "$MODE" in --check|--install) ;; *) echo "uso: $0 [--check|--install]"; exit 2;; esac

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PG_DEST="${PG_BACKUP_DEST:-$HOME/cavaai-pgbackup.sh}"
LIB_DIR="${VM_BACKUP_LIB_DIR:-/usr/local/lib/gerarai-backup}"

# origen_en_repo:destino
PAIRS=(
  "scripts/ops/pg-daily-backup.sh:$PG_DEST"
  "scripts/ops/check-backup-freshness.sh:$LIB_DIR/check-backup-freshness.sh"
  "scripts/ops/qdrant-snapshot.sh:$LIB_DIR/qdrant-snapshot.sh"
  # Fiabilidad/disco: sin esto, check-disk/heartbeat/prune existian en el
  # repo pero ningun timer del host podia ejecutar la version del repo.
  "scripts/ops/check-disk-space.sh:$LIB_DIR/check-disk-space.sh"
  "scripts/ops/check-scheduler-heartbeat.sh:$LIB_DIR/check-scheduler-heartbeat.sh"
  "scripts/ops/prune-old-deploy-images.sh:$LIB_DIR/prune-old-deploy-images.sh"
  "scripts/ops/prune-old-deploy-containers.sh:$LIB_DIR/prune-old-deploy-containers.sh"
)

sha() { sha256sum "$1" 2>/dev/null | awk '{print $1}'; }

drift=0
for pair in "${PAIRS[@]}"; do
  src="$REPO_ROOT/${pair%%:*}"
  dst="${pair#*:}"
  [[ -f "$src" ]] || { echo "[install-backup] ERROR falta en el repo: ${pair%%:*}"; exit 1; }
  if [[ ! -f "$dst" ]]; then
    echo "[install-backup] DRIFT ${pair%%:*} -> $dst (no instalado)"
    drift=1
  elif [[ "$(sha "$src")" == "$(sha "$dst")" ]]; then
    echo "[install-backup] OK $dst al dia"
  else
    echo "[install-backup] DRIFT ${pair%%:*} -> $dst (sha distinto)"
    drift=1
  fi
done

if [[ "$MODE" == "--check" ]]; then
  (( drift == 0 )) || { echo "[install-backup] hay drift repo<->VM; instala con --install en ventana"; exit 1; }
  echo "[install-backup] sin drift"
  exit 0
fi

# --install: no reemplazar un script mientras su unit lo esta ejecutando.
if [[ "${SKIP_UNIT_GUARD:-0}" != "1" ]] && command -v systemctl >/dev/null; then
  for unit in cavaai-pgbackup.service gerarai-storage-backup.service \
              gerarai-qdrant-backup.service gerarai-backup-freshness.service \
              gerarai-storage-restore-test.service; do
    if [[ "$(systemctl is-active "$unit" 2>/dev/null || true)" == "active" ]]; then
      echo "[install-backup] ERROR $unit esta en marcha; espera a que termine"
      exit 1
    fi
  done
fi

TS="$(date -u +%Y%m%dT%H%M%SZ)"
for pair in "${PAIRS[@]}"; do
  src="$REPO_ROOT/${pair%%:*}"
  dst="${pair#*:}"
  if [[ -f "$dst" && "$(sha "$src")" == "$(sha "$dst")" ]]; then
    continue
  fi
  mkdir -p "$(dirname "$dst")"
  if [[ -f "$dst" ]]; then
    cp -p "$dst" "$dst.bak-$TS"
    echo "[install-backup] rollback guardado: $dst.bak-$TS"
  fi
  install -m 0755 "$src" "$dst.tmp-$$"
  mv "$dst.tmp-$$" "$dst"
  echo "[install-backup] instalado $dst"
done
echo "[install-backup] hecho; verifica con --check y la proxima pasada de cada timer"
