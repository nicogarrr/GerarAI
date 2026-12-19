#!/usr/bin/env bash
# Frescura de backups de la VM (complemento de check-disk-space.sh).
#
# Motivo (medido 18-nov-2026): los backups diarios de Postgres, Mongo y Garage
# escriben en su log y nadie los vigila; si el cron deja de correr, nadie se
# entera hasta el desastre (memoria del proyecto: "no failure alert yet").
# Este chequeo sale con codigo 1 si el artefacto mas reciente de un pilar
# supera su edad maxima o no existe, e imprime una linea por pilar con la edad
# MEDIDA para que un cron la mande por el canal de alertas. SOLO LEE: nunca
# borra, crea ni modifica nada.
#
# Pilares y contratos (medidos en el repo):
#   - postgres: cuentan dumps con marca .verified (restauracion estricta) o
#     .verified-light (verificacion ligera diaria) de
#     scripts/ops/pg-daily-backup.sh; un dump sin marca no es un backup.
#     Una marca cuyo dump ya no existe o esta vacio (marcador huerfano:
#     borrado manual, limpieza de disco, rotacion a medias) tampoco cuenta:
#     sin esta regla la frescura daba verde sobre un backup inexistente.
#     Igual para el resto de pilares: un artefacto de 0 bytes no es backup.
#     Se elige el candidato VALIDO mas reciente; los invalidos se saltan y,
#     si no queda ninguno valido, se alerta nombrando el motivo.
#     Ademas se vigila aparte la edad de la ultima restauracion ESTRICTA
#     (postgres-full, PG_FULL_MAX_AGE_H defecto 192 = semanal + 1 dia): la
#     verificacion ligera diaria no debe tapar que la estricta dejo de correr.
#   - mongo: artefactos mongo-*.archive.gz.age de scripts/mongo-backup.sh.
#   - garage: el backup diario vive hoy SOLO en la VM (sin script en el repo),
#     asi que hay que declarar GARAGE_DIR (y si hace falta GARAGE_PATTERN).
#     Sin GARAGE_DIR el chequeo ALERTA: un pilar sin vigilar es el fallo.
#   - qdrant: snapshots *.snapshot de scripts/ops/qdrant-snapshot.sh.
#
# Variables (todas opcionales salvo la vigilancia de garage):
#   PG_DIR (defecto ~/backups)                   PG_MAX_AGE_H (defecto 26)
#   MONGO_DIR (defecto <repo>/backups-mongo)      MONGO_MAX_AGE_H (defecto 192, cron semanal)
#   GARAGE_DIR (sin defecto)                     GARAGE_PATTERN (defecto 'garage-*')
#   GARAGE_MAX_AGE_H (defecto 26)                GARAGE_CHECK=off lo desactiva a sabiendas
#   QDRANT_DIR (defecto ~/backups/qdrant)        QDRANT_PATTERN (defecto '*.snapshot')
#   QDRANT_MAX_AGE_H (defecto 26)                QDRANT_CHECK=off lo desactiva a sabiendas
#   RESTORE_DRILL_DIR (sin defecto)              marcas '<pilar>-restore-*.verified'
#   RESTORE_DRILL_MAX_AGE_H (defecto 2208=92d)   RESTORE_DRILL_CHECK=off lo desactiva
#
# Restauracion periodica (P5): la frescura del artefacto no prueba que se
# pueda restaurar. Postgres ya tiene restauracion estricta semanal
# (postgres-full); mongo/garage/qdrant necesitan un drill trimestral en
# entorno efimero/aislado que deje su marca '<pilar>-restore-<ts>.verified'
# en RESTORE_DRILL_DIR solo tras verificar el contenido restaurado, con
# la evidencia dentro (conteos/documento de muestra): una marca vacia
# no cuenta, igual que un artefacto de 0 bytes. Sin
# RESTORE_DRILL_DIR el chequeo ALERTA: un drill sin vigilar no se hace.
#
# Uso: ./scripts/ops/check-backup-freshness.sh
# Cron sugerido (host): 30 8 * * * /ruta/check-backup-freshness.sh || avisar
set -euo pipefail

es_entero() { case "${1}" in ''|*[!0-9]*) return 1;; esac; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PG_DIR="${PG_DIR:-$HOME/backups}"
MONGO_DIR="${MONGO_DIR:-$REPO_ROOT/backups-mongo}"
PG_MAX_AGE_H="${PG_MAX_AGE_H:-26}"
PG_FULL_MAX_AGE_H="${PG_FULL_MAX_AGE_H:-192}"
MONGO_MAX_AGE_H="${MONGO_MAX_AGE_H:-192}"
GARAGE_MAX_AGE_H="${GARAGE_MAX_AGE_H:-26}"
GARAGE_DIR="${GARAGE_DIR:-}"
GARAGE_PATTERN="${GARAGE_PATTERN:-garage-*}"
GARAGE_CHECK="${GARAGE_CHECK:-on}"
QDRANT_DIR="${QDRANT_DIR:-$HOME/backups/qdrant}"
QDRANT_PATTERN="${QDRANT_PATTERN:-*.snapshot}"
QDRANT_MAX_AGE_H="${QDRANT_MAX_AGE_H:-26}"
QDRANT_CHECK="${QDRANT_CHECK:-on}"
RESTORE_DRILL_DIR="${RESTORE_DRILL_DIR:-}"
RESTORE_DRILL_MAX_AGE_H="${RESTORE_DRILL_MAX_AGE_H:-2208}"
RESTORE_DRILL_CHECK="${RESTORE_DRILL_CHECK:-on}"

for var in PG_MAX_AGE_H PG_FULL_MAX_AGE_H MONGO_MAX_AGE_H GARAGE_MAX_AGE_H QDRANT_MAX_AGE_H RESTORE_DRILL_MAX_AGE_H; do
  eval "valor=\${${var}}"
  es_entero "${valor}" || { echo "[backup-freshness] ${var} debe ser un entero de horas (p. ej. 26)"; exit 2; }
done

# Un mtime mas de 60 s por delante del reloj no es evidencia de frescura.
# Se ignora y se busca el siguiente candidato util, sin ocultar que faltan backups.
readonly MAX_FUTURE_SKEW_S=60
fail=0

check_pillar() {
  # $5 opcional: 'pg-marker' exige ademas que el dump de la marca exista y
  # no este vacio; sin $5 basta artefacto no vacio.
  local nombre="$1" dir="$2" patron="$3" max_h="$4" tipo="${5:-artefacto}"
  local ahora corte linea candidata ts edad_h reciente dump invalidos=0 futuros=0
  ahora=$(date +%s)
  corte=$(( ahora - max_h * 3600 ))
  if [ ! -d "${dir}" ]; then
    echo "[backup-freshness] ALERTA ${nombre}: no existe el directorio ${dir}"
    return 1
  fi
  linea=""
  while IFS= read -r candidata; do
    [ -n "${candidata}" ] || continue
    ts="${candidata%% *}"; ts="${ts%.*}"
    if (( ts > ahora + MAX_FUTURE_SKEW_S )); then
      futuros=$((futuros + 1)); continue
    fi
    reciente="${candidata#* }"
    if [ ! -s "${reciente}" ]; then
      invalidos=$((invalidos + 1)); continue
    fi
    if [ "${tipo}" = "pg-marker" ]; then
      dump="${reciente%.verified-light}"; dump="${dump%.verified}"
      if [ ! -s "${dump}" ]; then
        invalidos=$((invalidos + 1)); continue
      fi
    fi
    linea="${candidata}"
    break
  done < <(find "${dir}" -maxdepth 1 -type f -name "${patron}" -printf '%T@ %p\n' 2>/dev/null | sort -rn)
  if [ -z "${linea}" ]; then
    if [ "${futuros}" -gt 0 ]; then
      echo "[backup-freshness] ALERTA ${nombre}: ningun candidato valido; ${futuros} con mtime en el futuro (tolerancia ${MAX_FUTURE_SKEW_S}s)"
    elif [ "${invalidos}" -gt 0 ]; then
      echo "[backup-freshness] ALERTA ${nombre}: ${invalidos} candidato(s) '${patron}' en ${dir} pero ninguno valido (artefacto vacio o marcador huerfano sin dump)"
    else
      echo "[backup-freshness] ALERTA ${nombre}: ningun artefacto '${patron}' en ${dir}"
    fi
    return 1
  fi
  ts="${linea%% *}"; ts="${ts%.*}"
  reciente="${linea#* }"
  edad_h=$(( (ahora - ts) / 3600 ))
  if [ "${ts}" -lt "${corte}" ]; then
    echo "[backup-freshness] ALERTA ${nombre}: el mas reciente tiene ${edad_h} h (max ${max_h} h): ${reciente}"
    return 1
  fi
  echo "[backup-freshness] OK ${nombre}: ${edad_h} h desde el ultimo backup verificado (max ${max_h} h)"
  return 0
}

check_pillar postgres "${PG_DIR}" 'pg-daily-*.sql.gz.verified*' "${PG_MAX_AGE_H}" pg-marker || fail=1
# Ultima restauracion estricta: marca .verified (no -light) con strict_restore=ok.
check_postgres_full() {
  local ahora corte linea candidata ts edad_h reciente p futuros=0
  ahora=$(date +%s)
  corte=$(( ahora - PG_FULL_MAX_AGE_H * 3600 ))
  linea=""
  while IFS= read -r candidata; do
    [ -n "${candidata}" ] || continue
    p="${candidata#* }"
    # Marcador huerfano (dump borrado o vacio) no prueba restauracion alguna.
    if [ -s "${p%.verified}" ] && grep -q '^strict_restore=ok' "$p" 2>/dev/null; then
      ts="${candidata%% *}"; ts="${ts%.*}"
      if (( ts > ahora + MAX_FUTURE_SKEW_S )); then
        futuros=$((futuros + 1)); continue
      fi
      linea="${candidata}"
      break
    fi
  done < <(find "${PG_DIR}" -maxdepth 1 -type f -name 'pg-daily-*.sql.gz.verified' -printf '%T@ %p\n' 2>/dev/null | sort -rn)
  if [ -z "${linea}" ]; then
    if [ "${futuros}" -gt 0 ]; then
      echo "[backup-freshness] ALERTA postgres-full: ninguna restauracion estricta valida; ${futuros} marca(s) con mtime en el futuro (tolerancia ${MAX_FUTURE_SKEW_S}s)"
    else
      echo "[backup-freshness] ALERTA postgres-full: ninguna restauracion estricta verificada con dump presente en ${PG_DIR}"
    fi
    return 1
  fi
  ts="${linea%% *}"; ts="${ts%.*}"
  reciente="${linea#* }"
  edad_h=$(( (ahora - ts) / 3600 ))
  if [ "${ts}" -lt "${corte}" ]; then
    echo "[backup-freshness] ALERTA postgres-full: la ultima restauracion estricta tiene ${edad_h} h (max ${PG_FULL_MAX_AGE_H} h): ${reciente}"
    return 1
  fi
  echo "[backup-freshness] OK postgres-full: ${edad_h} h desde la ultima restauracion estricta (max ${PG_FULL_MAX_AGE_H} h)"
  return 0
}
check_postgres_full || fail=1
check_pillar mongo "${MONGO_DIR}" 'mongo-*.archive.gz.age' "${MONGO_MAX_AGE_H}" || fail=1
if [ "${GARAGE_CHECK}" = "off" ]; then
  echo "[backup-freshness] garage: chequeo desactivado explicitamente (GARAGE_CHECK=off)"
elif [ -z "${GARAGE_DIR}" ]; then
  echo "[backup-freshness] ALERTA garage: GARAGE_DIR no definido; el backup diario de Garage vive solo en la VM y queda sin vigilar"
  fail=1
else
  check_pillar garage "${GARAGE_DIR}" "${GARAGE_PATTERN}" "${GARAGE_MAX_AGE_H}" || fail=1
fi
if [ "${QDRANT_CHECK}" = "off" ]; then
  echo "[backup-freshness] qdrant: chequeo desactivado explicitamente (QDRANT_CHECK=off)"
else
  check_pillar qdrant "${QDRANT_DIR}" "${QDRANT_PATTERN}" "${QDRANT_MAX_AGE_H}" || fail=1
fi
if [ "${RESTORE_DRILL_CHECK}" = "off" ]; then
  echo "[backup-freshness] restore-drill: chequeo desactivado explicitamente (RESTORE_DRILL_CHECK=off)"
elif [ -z "${RESTORE_DRILL_DIR}" ]; then
  echo "[backup-freshness] ALERTA restore-drill: RESTORE_DRILL_DIR no definido; los drills trimestrales de mongo/garage/qdrant quedan sin vigilar"
  fail=1
else
  for pilar in mongo garage qdrant; do
    check_pillar "restore-${pilar}" "${RESTORE_DRILL_DIR}" "${pilar}-restore-*.verified" "${RESTORE_DRILL_MAX_AGE_H}" || fail=1
  done
fi
exit "${fail}"
