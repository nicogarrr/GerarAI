#!/usr/bin/env bash
# Backup programado de Garage (objetos) usando el backup verificado del repo.
#
# Motivo: el backup diario de Garage vivia SOLO en la VM, sin script en el
# repo (docs/BACKUP_RESTORE.md, brecha abierta). Este wrapper codifica ese
# pilar sobre data-engine/scripts/backup/backup_minio.py --no-enable-versioning
# (Garage no tiene versionado de objetos; el manifiesto lo declara), que copia
# objeto a objeto con sha256 por clave. No sustituye al job actual de la VM
# hasta probarlo a mano contra Garage real y comparar artefactos.
#
# Reglas fail-closed:
#   - Sin endpoint y credenciales por ENTORNO no arranca (nada de defaults de
#     desarrollo en un backup programado, y el secreto nunca va por argv:
#     los argumentos son visibles en ps).
#   - La marca garage-<ts>.verified (la que vigila check-backup-freshness.sh
#     con GARAGE_DIR=OUT_DIR y patron garage-*) solo se escribe tras verificar
#     que el sha256 del artefacto coincide con el fragmento del backup y que
#     el tar.gz lista. Un fallo no deja marca ni rota copias anteriores.
#   - La retencion solo borra backups CON marca verificada, conservando los
#     KEEP mas recientes; directorios sin marca no se tocan.
#
# Variables:
#   GARAGE_ENDPOINT / OBJECT_STORAGE_ENDPOINT  host:port S3 de Garage (obligatorio)
#   GARAGE_ACCESS_KEY / OBJECT_STORAGE_ACCESS_KEY   (obligatorio, por entorno)
#   GARAGE_SECRET_KEY / OBJECT_STORAGE_SECRET_KEY   (obligatorio, por entorno)
#   GARAGE_BUCKET   bucket (defecto research)
#   OUT_DIR         destino (defecto ~/backups/garage)
#   KEEP            backups verificados a conservar (defecto 7)
#   PYTHON_BIN      python con las dependencias de data-engine (defecto python3)
#
# Uso: GARAGE_ENDPOINT=... ./scripts/ops/garage-backup.sh
# Cron sugerido (host, tras probarlo a mano): 35 4 * * * .../garage-backup.sh
set -euo pipefail
# Objetos de usuarios: nunca legibles por otros usuarios del host.
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
ENDPOINT="${GARAGE_ENDPOINT:-${OBJECT_STORAGE_ENDPOINT:-}}"
BUCKET="${GARAGE_BUCKET:-research}"
OUT_DIR="${OUT_DIR:-$HOME/backups/garage}"
KEEP="${KEEP:-7}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

case "${KEEP}" in ''|*[!0-9]*) echo "[garage-backup] KEEP debe ser un numero (p. ej. 7)"; exit 2;; esac
[ "${KEEP}" -ge 1 ] || { echo "[garage-backup] KEEP debe ser al menos 1"; exit 2; }
[ -n "${ENDPOINT}" ] || {
  echo "[garage-backup] ERROR: define GARAGE_ENDPOINT (u OBJECT_STORAGE_ENDPOINT); no se adivina el endpoint de Garage"
  exit 2
}
if [ -z "${GARAGE_ACCESS_KEY:-${OBJECT_STORAGE_ACCESS_KEY:-}}" ] || \
   [ -z "${GARAGE_SECRET_KEY:-${OBJECT_STORAGE_SECRET_KEY:-}}" ]; then
  echo "[garage-backup] ERROR: credenciales Garage por entorno obligatorias (GARAGE_ACCESS_KEY/GARAGE_SECRET_KEY u OBJECT_STORAGE_*); sin defaults de desarrollo"
  exit 2
fi
command -v "${PYTHON_BIN}" >/dev/null || { echo "[garage-backup] falta ${PYTHON_BIN}"; exit 2; }

mkdir -p "${OUT_DIR}"
chmod 700 "${OUT_DIR}"
# Un solo backup cada vez: dos copias simultaneas se pisarian la retencion.
exec 9>"${OUT_DIR}/.garage-backup.lock"
if command -v flock >/dev/null; then
  flock -n 9 || { echo "[garage-backup] ya hay un backup en marcha; no se solapa"; exit 1; }
fi

TS="$(date -u +%Y%m%dT%H%M%S)"
DEST="${OUT_DIR}/garage-${TS}"
[ ! -e "${DEST}" ] || { echo "[garage-backup] ERROR: ${DEST} ya existe; no se sobrescribe un backup"; exit 1; }

cleanup_failed() {
  # Sin marca verificada no es un backup: se retira el intento incompleto
  # para no llenar el disco ni confundir la retencion. Las copias
  # verificadas anteriores no se tocan en ningun fallo.
  rm -rf "${DEST}"
}
trap cleanup_failed ERR

# El secreto viaja en el entorno heredado (backup_minio lo lee de ahi);
# en argv solo van endpoint, bucket y rutas.
(cd "${REPO_ROOT}/data-engine" && "${PYTHON_BIN}" -m scripts.backup.backup_minio \
  --out "${DEST}" \
  --endpoint "${ENDPOINT}" \
  --bucket "${BUCKET}" \
  --no-enable-versioning \
  --fragment-out "${DEST}/fragment.json")

# Verificacion independiente del proceso que copio: sha256 del artefacto
# contra el fragmento + tar listable. Sin esto no hay marca.
"${PYTHON_BIN}" - "${DEST}" <<'PYEOF'
import hashlib, json, sys, tarfile
from pathlib import Path

dest = Path(sys.argv[1])
fragment = json.loads((dest / "fragment.json").read_text(encoding="utf-8"))
artifacts = [a for a in fragment.get("artifacts", []) if a.get("pillar") == "minio"]
if len(artifacts) != 1:
    raise SystemExit(f"[garage-backup] fragmento sin exactamente un artefacto: {len(artifacts)}")
artifact = artifacts[0]
archive = dest / artifact["path"]
digest = hashlib.sha256(archive.read_bytes()).hexdigest()
if digest != artifact["sha256"]:
    raise SystemExit("[garage-backup] sha256 del artefacto no coincide con el fragmento")
if archive.stat().st_size != artifact["bytes"] or archive.stat().st_size == 0:
    raise SystemExit("[garage-backup] tamano del artefacto no coincide o esta vacio")
with tarfile.open(archive, "r:gz") as tar:
    names = tar.getnames()
objects = fragment.get("minio", {}).get("object_count")
if objects is not None and len(names) != objects:
    raise SystemExit(f"[garage-backup] el tar lista {len(names)} objetos y el fragmento declara {objects}")
print(f"[garage-backup] verificado: {len(names)} objetos, sha256 {digest[:12]}...")
PYEOF

trap - ERR
printf 'garage_backup=ok\nsha256_verified=ok\n' > "${DEST}.verified"
echo "[garage-backup] ok: ${DEST} (marca ${DEST}.verified)"

# Retencion: solo directorios con marca, de mas nuevo a mas viejo.
count=0
for marker in $(ls -1t "${OUT_DIR}"/garage-*.verified 2>/dev/null); do
  count=$((count + 1))
  if [ "${count}" -gt "${KEEP}" ]; then
    old="${marker%.verified}"
    echo "[garage-backup] retencion: borrando ${old} (conservando ${KEEP})"
    rm -rf "${old}" "${marker}"
  fi
done
