#!/usr/bin/env bash
# Latido del planificador: quien vigila al vigilante.
#
# Motivo (medido 18-nov-2026): los watchdogs in-app (colas, salud de
# fuentes, conexiones PG, frescura) los dispara el planificador
# (cavaai-scheduler). Si ese proceso muere o un job deja de registrarse,
# TODO queda en silencio y el panel parece sano: ningun watchdog puede
# alertar de su propia muerte. Cada job que termina bien escribe
# scheduler:heartbeat:<job> en Redis (ISO UTC; ver
# app/services/scheduler_heartbeat.py). Este chequeo corre en el host por
# cron: para cada job vigilado exige latido presente, legible y dentro de
# su margen; si no, exit 1 nombrando los jobs. Nunca escribe ni borra nada:
# lo no verificable alerta, no pasa por sano.
#
# Uso: ./check-scheduler-heartbeat.sh [JOB:MAX_AGE_SEG ...]
#   --alert-evaluation-status: diagnóstico interno JSON de solo ese job.
#   No acredita ejecución del worker, reglas evaluadas ni entrega de avisos.
#   Sin argumentos vigila los watchdogs con 2x su cadencia + 10 min:
#     source_health_watchdog:1200      (cadencia 5 min)
#     queue_watchdog:1200              (cadencia 5 min)
#     db_connection_watchdog:1200      (cadencia 5 min)
#     source_freshness_watchdog:7800   (cadencia 60 min)
#   Entorno: REDIS_CONTAINER (defecto cavaai-redis), DOCKER_BIN (defecto docker).
# Cron sugerido (host): */10 * * * * /ruta/check-scheduler-heartbeat.sh || avisar
set -u

REDIS_CONTAINER="${REDIS_CONTAINER:-cavaai-redis}"
DOCKER_BIN="${DOCKER_BIN:-docker}"

read_job_heartbeat() {
  "${DOCKER_BIN}" exec "${REDIS_CONTAINER}" redis-cli GET "scheduler:heartbeat:$1" 2>/dev/null
}

alert_evaluation_status() {
  local job=alert_rule_evaluation state=unknown age=null raw stamp now
  # Tres intervalos de 5 min, margen para el jitter de hasta 60 s y un reinicio breve.
  local max_age=900 future_tolerance=60
  local iso_utc='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(\+00:00|Z)$'
  if raw="$(read_job_heartbeat "${job}")" && [[ "${raw}" =~ ${iso_utc} ]] &&
     stamp="$(date -d "${raw}" +%s 2>/dev/null)" && now="$(date +%s)" &&
     [[ "${stamp}" =~ ^-?[0-9]+$ && "${now}" =~ ^[0-9]+$ ]]; then
    age=$(( now - stamp ))
    if (( age < -future_tolerance || age > max_age )); then
      state=stale
    else
      state=ok
    fi
  fi
  printf '{"job":"%s","stage":"scheduler_dispatch","state":"%s","age_seconds":%s,"max_age_seconds":%s}\n' \
    "${job}" "${state}" "${age}" "${max_age}"
  [ "${state}" = ok ]
}

if [ "${1:-}" = --alert-evaluation-status ]; then
  if [ "$#" -ne 1 ]; then
    printf '%s\n' 'Uso: check-scheduler-heartbeat.sh --alert-evaluation-status' >&2
    exit 2
  fi
  alert_evaluation_status
  exit $?
fi

if [ "$#" -gt 0 ]; then
  WATCHED=("$@")
else
  WATCHED=(
    source_health_watchdog:1200
    queue_watchdog:1200
    db_connection_watchdog:1200
    source_freshness_watchdog:7800
  )
fi

NOW=$(date +%s)
FAIL=0
for par in "${WATCHED[@]}"; do
  job="${par%%:*}"
  max="${par##*:}"
  case "${job}" in
    ''|*[!A-Za-z0-9_-]*) echo "[scheduler-hb] ERROR: nombre de job invalido: ${job}"; exit 2;;
  esac
  case "${max}" in
    ''|*[!0-9]*) echo "[scheduler-hb] ERROR: margen invalido para ${job}: ${max}"; exit 2;;
  esac

  raw="$(read_job_heartbeat "${job}")"
  if [ $? -ne 0 ]; then
    echo "[scheduler-hb] ALERTA ${job}: no se pudo leer Redis (${REDIS_CONTAINER}); latido no verificable"
    FAIL=1
    continue
  fi
  if [ -z "${raw}" ]; then
    echo "[scheduler-hb] ALERTA ${job}: sin latido registrado (planificador parado o job no registrado)"
    FAIL=1
    continue
  fi
  ts=$(date -d "${raw}" +%s 2>/dev/null)
  if [ -z "${ts}" ]; then
    echo "[scheduler-hb] ALERTA ${job}: latido ilegible (${raw})"
    FAIL=1
    continue
  fi
  age=$(( NOW - ts ))
  if [ "${age}" -gt "${max}" ]; then
    echo "[scheduler-hb] ALERTA ${job}: ultimo latido hace ${age}s (margen ${max}s); planificador parado o job caido"
    FAIL=1
    continue
  fi
  echo "[scheduler-hb] OK ${job}: ultimo latido hace ${age}s (margen ${max}s)"
done

[ "${FAIL}" -eq 0 ] || exit 1
echo "[scheduler-hb] OK: ${#WATCHED[@]} jobs con latido fresco"
