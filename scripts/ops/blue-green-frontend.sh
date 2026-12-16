#!/usr/bin/env bash
# Blue-green del frontend Oracle, versionado en el repo.
#
# Por que existe: el despliegue blue-green real vivia solo en scripts de la
# VM (dep-rapido-*.sh) que leian .env.frontend.production desde un directorio
# final-* concreto. Si ese directorio se poda o se renombra, el deploy muere
# antes de empezar y nadie puede revisarlo en un PR. El script del repo
# (scripts/deploy.sh) recrea en el sitio: no hay candidato sano antes del
# corte ni rollback por alias.
#
# Contrato:
#   - El env vive en una ruta ESTABLE fuera del checkout:
#       ${GERARAI_ENV_DIR:-$HOME/.config/gerarai}/.env.frontend.production
#     (sobreescribible con FRONTEND_ENV_FILE). Una ruta bajo un directorio
#     final-* se rechaza: esa es justo la fragilidad que se cierra.
#   - El candidato se levanta SIN el alias gerarai-frontend (override
#     docker-compose.frontend.candidate.yml) en un puerto loopback libre del
#     pool 3300-3302, se espera su healthcheck y se hace smoke a /sign-in.
#     Solo entonces se le conecta el alias (Caddy empieza a repartir entre
#     viejo y nuevo), se desconecta el viejo de la red y se verifica el
#     sitio publico. Si la verificacion falla, rollback: se reconecta el
#     viejo con el alias y se desconecta el candidato.
#   - El contenedor viejo queda parado, no borrado: es el rollback rapido.
#     La poda sigue siendo scripts/ops/prune-old-deploy-containers.sh.
#   - Fail-closed: sin docker/compose >= 2.24 (!override), sin red backend,
#     con 0 o >1 frontends vivos, con el candidato ya existente, con menos
#     de GERARAI_MIN_FREE_GB (defecto 45) libres o con el env legible por
#     grupo/otros, no se toca nada.
#   - Nunca se imprime ningun valor del env: solo presencia de claves.
#
# Uso:
#   scripts/ops/blue-green-frontend.sh --sha <40 hex>            # dry-run
#   scripts/ops/blue-green-frontend.sh --sha <40 hex> --apply    # despliega
#   GERARAI_ENV_DIR=/ruta/estable scripts/ops/blue-green-frontend.sh ...
set -euo pipefail

SHA=""
MODE="--dry-run"
while [ $# -gt 0 ]; do
  case "$1" in
    --sha) SHA="${2:-}"; shift 2 ;;
    --apply) MODE="--apply"; shift ;;
    --dry-run) MODE="--dry-run"; shift ;;
    *) echo "uso: $0 --sha <40 hex> [--dry-run|--apply]"; exit 2 ;;
  esac
done
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "[blue-green] ERROR: --sha debe ser el SHA completo (40 hex minusculas)"; exit 2; }
[ "$SHA" != "0000000000000000000000000000000000000000" ] || { echo "[blue-green] ERROR: SHA nulo"; exit 2; }

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$REPO_ROOT"
SHORT="${SHA:0:8}"
PROJECT="live-main-${SHORT}"
CANDIDATE="${PROJECT}-frontend-oracle-1"
IMAGE_TAG="main-${SHORT}"
ALIAS="gerarai-frontend"
NETWORK="${BACKEND_DOCKER_NETWORK:-cavaai_default}"
ENV_DIR="${GERARAI_ENV_DIR:-$HOME/.config/gerarai}"
ENV_FILE="${FRONTEND_ENV_FILE:-$ENV_DIR/.env.frontend.production}"
MIN_FREE_GB="${GERARAI_MIN_FREE_GB:-45}"
PUBLIC_URL="${GERARAI_PUBLIC_URL:-https://gerarai.es}"
case "$MIN_FREE_GB" in ''|*[!0-9]*) echo "[blue-green] ERROR: GERARAI_MIN_FREE_GB debe ser un entero"; exit 2 ;; esac

# La fragilidad que se cierra: env bajo un directorio efimero final-*.
case "/$ENV_FILE/" in
  */final-*/)
    echo "[blue-green] ERROR: el env no puede vivir bajo un directorio final-*: $ENV_FILE"
    echo "[blue-green] Muevelo a una ruta estable, p. ej. $HOME/.config/gerarai/.env.frontend.production (chmod 600)"
    exit 1 ;;
esac

log() { echo "[blue-green] $*"; }

if [ "$MODE" = "--dry-run" ]; then
  log "dry-run: proyecto=$PROJECT candidato=$CANDIDATE imagen=cavaai-frontend:$IMAGE_TAG"
  log "dry-run: env estable=$ENV_FILE red=$NETWORK alias=$ALIAS pool=3300-3302"
  log "dry-run: plan: validar env/disco/red + gate de backup -> build -> candidato sin alias -> health+smoke -> conectar alias -> desconectar viejo -> verificar $PUBLIC_URL/sign-in -> parar viejo (rollback conservado)"
  log "dry-run: no se ha ejecutado docker; repite con --apply para desplegar"
  exit 0
fi

# --- Preflight (sin tocar nada) -------------------------------------------
command -v docker >/dev/null || { log "ERROR: no hay docker en PATH"; exit 1; }
command -v curl >/dev/null || { log "ERROR: no hay curl en PATH"; exit 1; }
command -v flock >/dev/null || { log "ERROR: no hay flock en PATH"; exit 1; }
compose_version="$(docker compose version --short 2>/dev/null || true)"
# !override en el override de candidato exige Compose >= 2.24.
if ! printf '%s\n' "$compose_version" | grep -qE '^v?([3-9][0-9]*|2\.([2-9][0-9]|[3-9][0-9][0-9]*))(\.|$)'; then
  log "ERROR: docker compose >= 2.24 requerido (!override); detectado: ${compose_version:-desconocido}"
  exit 1
fi

[ -f "$ENV_FILE" ] || { log "ERROR: no existe el env estable $ENV_FILE"; exit 1; }
env_mode="$(stat -c '%a' "$ENV_FILE")"
case "$env_mode" in
  600|400) ;;
  *) log "ERROR: $ENV_FILE tiene modo $env_mode; debe ser 600 (contiene secretos)"; exit 1 ;;
esac
for key in NEXT_PUBLIC_APP_URL NEXT_PUBLIC_SITE_URL BETTER_AUTH_SECRET RESEARCH_AUTH_SECRET; do
  grep -qE "^${key}=.+" "$ENV_FILE" || { log "ERROR: falta ${key} con valor en el env (valor no impreso)"; exit 1; }
done
if grep -qiE '^[A-Z0-9_]+=.*(cambia-esto|cambia_esto|genera-|tu-correo|example\.com)' "$ENV_FILE"; then
  log "ERROR: el env conserva placeholders del example"; exit 1
fi

# Gate de backup obligatorio (orden de Nicolas, 2026-12-16): el swap no se
# hace sobre un backup sin validar. check-backup-freshness.sh sale !=0 si
# algun pilar esta caducado o sin vigilar; aqui aborta en preflight, antes
# de construir o tocar el alias. Escape solo explicito y ruidoso para el
# deploy que arregla el propio backup: GERARAI_SKIP_BACKUP_GATE=1.
if [ "${GERARAI_SKIP_BACKUP_GATE:-0}" = "1" ]; then
  log "AVISO: GERARAI_SKIP_BACKUP_GATE=1, gate de backup saltado a sabiendas"
else
  log "gate de backup: validando frescura/restauracion…"
  bash "$REPO_ROOT/scripts/ops/check-backup-freshness.sh" || {
    log "ERROR: backup no validado (ver arriba); no se toca nada. Arregla el backup o, solo si este deploy lo arregla, relanza con GERARAI_SKIP_BACKUP_GATE=1"
    exit 1
  }
fi

free_gb="$(df -Pk "$REPO_ROOT" | awk 'NR==2 {printf "%d", $4/1024/1024}')"
[ "$free_gb" -ge "$MIN_FREE_GB" ] || { log "ERROR: ${free_gb}G libres < ${MIN_FREE_GB}G exigidos"; exit 1; }

# Un solo deploy a la vez; el lock vive junto al env estable, no en el checkout.
exec 9>"$ENV_DIR/.blue-green.lock"
flock -n 9 || { log "ERROR: otro despliegue blue-green en curso (lock en $ENV_DIR)"; exit 1; }

docker network inspect "$NETWORK" >/dev/null 2>&1 \
  || { log "ERROR: no existe la red backend $NETWORK"; exit 1; }
if docker container inspect "$CANDIDATE" >/dev/null 2>&1; then
  log "ERROR: el candidato $CANDIDATE ya existe; revisalo o retiralo antes de redesplegar este SHA"
  exit 1
fi

# Exactamente un frontend vivo: si hay 0 no hay rollback y si hay >1 el
# alias ya esta repartido y no se sabe quien manda.
mapfile -t live_names < <(docker ps --filter "label=com.docker.compose.service=frontend-oracle" --format '{{.Names}}')
[ "${#live_names[@]}" -eq 1 ] || { log "ERROR: frontends vivos=${#live_names[@]} (esperado 1); no se toca nada"; exit 1; }
LIVE="${live_names[0]}"
[ "$LIVE" != "$CANDIDATE" ] || { log "ERROR: el SHA objetivo ya es el vivo"; exit 1; }
live_binding="$(docker port "$LIVE" 3000/tcp | head -n 1)"
live_port="${live_binding##*:}"
CANDIDATE_PORT=""
for port in 3300 3301 3302; do
  [ "$port" != "$live_port" ] && { CANDIDATE_PORT="$port"; break; }
done
[ -n "$CANDIDATE_PORT" ] || { log "ERROR: sin puerto libre en el pool 3300-3302 (vivo en $live_port)"; exit 1; }
log "vivo=$LIVE (puerto $live_port) candidato=$CANDIDATE (puerto $CANDIDATE_PORT) imagen=cavaai-frontend:$IMAGE_TAG"

COMPOSE=(docker compose -p "$PROJECT"
  -f docker-compose.frontend.yml
  -f docker-compose.frontend.candidate.yml
  --env-file "$ENV_FILE")
export FRONTEND_IMAGE_TAG="$IMAGE_TAG"
export FRONTEND_ENV_FILE="$ENV_FILE"
export FRONTEND_CANDIDATE_PORT="$CANDIDATE_PORT"
export APP_BUILD_SHA="$SHA"
export BACKEND_DOCKER_NETWORK="$NETWORK"

# El render debe probar el contrato antes de levantar: solo el puerto del
# candidato y ningun alias gerarai-frontend (si !override no se aplico,
# compose fundiria puertos/alias y el candidato recibiria trafico sin estar
# sano: en ese caso se aborta aqui, no en produccion).
rendered="$("${COMPOSE[@]}" config)"
# Herestrings, no pipes: con pipefail, grep -q cierra al casar y el printf
# builtin recibiria SIGPIPE matando el script sin mensaje.
grep -q "published: \"$CANDIDATE_PORT\"" <<<"$rendered" \
  || { log "ERROR: el render de compose no publica el puerto candidato $CANDIDATE_PORT"; exit 1; }
if grep -qE "published: \"(3300|3301|3302)\"" <<<"$rendered" \
   && [ "$(grep -cE 'published: "(3300|3301|3302)"' <<<"$rendered")" -ne 1 ]; then
  log "ERROR: el render publica mas de un puerto del pool (!override no aplicado)"; exit 1
fi
if grep -q "$ALIAS" <<<"$rendered"; then
  log "ERROR: el render del candidato contiene el alias $ALIAS (!override no aplicado)"; exit 1
fi

# --- Build + candidato sin trafico ----------------------------------------
log "construyendo cavaai-frontend:$IMAGE_TAG (el vivo sigue sirviendo)"
"${COMPOSE[@]}" build frontend-oracle
log "levantando candidato sin alias en 127.0.0.1:$CANDIDATE_PORT"
"${COMPOSE[@]}" up -d --no-build --wait --wait-timeout 300 frontend-oracle
curl -fsS -o /dev/null --max-time 15 "http://127.0.0.1:$CANDIDATE_PORT/sign-in" \
  || { log "ERROR: smoke del candidato /sign-in fallo; el vivo no se ha tocado"; exit 1; }
log "candidato sano; smoke /sign-in OK"

# --- Swap por alias con rollback -------------------------------------------
rollback() {
  log "ROLLBACK: reconectando $LIVE con el alias y desconectando $CANDIDATE"
  docker network connect --alias "$ALIAS" "$NETWORK" "$LIVE" 2>/dev/null || true
  docker network disconnect "$NETWORK" "$CANDIDATE" 2>/dev/null || true
}
docker network connect --alias "$ALIAS" "$NETWORK" "$CANDIDATE"
# Ambos tienen el alias un instante: Caddy reparte y ninguna peticion cae
# en un hueco. Despues el viejo sale de la red.
docker network disconnect "$NETWORK" "$LIVE"
sleep "${GERARAI_SWAP_GRACE_S:-5}"
if ! curl -fsS -o /dev/null --max-time 20 "$PUBLIC_URL/sign-in"; then
  rollback
  log "ERROR: verificacion publica $PUBLIC_URL/sign-in fallo tras el swap; rollback aplicado"
  exit 1
fi
if ! curl -fsS -o /dev/null --max-time 15 "http://127.0.0.1:$CANDIDATE_PORT/sign-in"; then
  rollback
  log "ERROR: el candidato dejo de responder tras el swap; rollback aplicado"
  exit 1
fi

# El viejo queda parado como rollback rapido (no se borra ni se renombra:
# su nombre live-main-<sha8>-... identifica que release era).
docker stop "$LIVE" >/dev/null
log "OK: $CANDIDATE sirve $PUBLIC_URL (puerto $CANDIDATE_PORT); rollback parado: $LIVE"
log "OK: sha=$SHA imagen=cavaai-frontend:$IMAGE_TAG env=$ENV_FILE"
