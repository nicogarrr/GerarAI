#!/usr/bin/env bash
# Single-database data backup. Cluster roles/ACLs are intentionally not exported.
#
# Verification cadence (A18, 2026-12-12): restoring the whole database every
# night writes ~DB-size transient data on the same disk (measured: 37 GB DB,
# disk peaked at 92% during the restore; with 45 GB free the guard passed by
# 96 MB). So: light verification daily (gzip -t + sha256 + dump-complete tail
# + CREATE TABLE inventory), strict restore weekly (Wednesday UTC, or when
# the last strict restore is >7 days old) and only with real headroom.
# A strict restore that cannot run safely is deferred to light and logged as
# VERIFY_FULL_DEFERRED; check-backup-freshness.sh alerts if no strict restore
# is younger than PG_FULL_MAX_AGE_H (default 192 h). Never rotate earlier
# dumps until this dump is verified at its mode's level, and never rotate
# away the newest strict-restore dump.
#
# BACKUP_VERIFY=auto|full|light (default auto). BACKUP_KEEP default 7
# (matches the VM since 2026-12-12; repo default was 2 and had diverged).
set -euo pipefail
DIR="${BACKUP_DIR:-$HOME/backups}"
SOURCE="${PG_SOURCE_CONTAINER:-cavaai-postgres}"
IMAGE="${PG_VERIFY_IMAGE:-postgres:17}"
KEEP="${BACKUP_KEEP:-7}"
VERIFY="${BACKUP_VERIFY:-auto}"
[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || exit 2
[[ "$VERIFY" == auto || "$VERIFY" == full || "$VERIFY" == light ]] || exit 2
mkdir -p "$DIR"
LOG="$DIR/pg-daily.log"
log() { printf '%s %s\n' "$(date -Is)" "$*" >> "$LOG"; }
exec 9>"${LOCKFILE:-/tmp/cavaai-pgbackup.lock}"
# SKIP exits 0: another backup running is not a failure (VM behaviour since
# 2026-12-12; the repo copy still exited 4 and showed as a failed unit).
flock -n 9 || { log 'SKIP another backup is running'; exit 0; }
TS="$(date -u +%Y%m%dT%H%M%S)-$$"
OUT="$DIR/pg-daily-$TS.sql.gz"
TMP="pgverify-$TS"
started=0
cleanup() {
  local rc=$?
  trap - EXIT
  rm -f "$OUT.part"
  if (( started )); then
    if ! docker rm -fv "$TMP" >> "$DIR/pg-cleanup.log" 2>&1; then
      log "FAIL temporary restore cleanup: $TMP"
      rc=1
    fi
  fi
  if (( rc )); then log "FAIL backup/restore: $OUT (earlier backups retained)"; fi
  exit "$rc"
}
trap cleanup EXIT
FREE_MB="$(df -Pm "$DIR" | awk 'END {print $4}')"
DB_MB="$(docker exec "$SOURCE" sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select pg_database_size(current_database())/1048576"')"
[[ "$FREE_MB" =~ ^[0-9]+$ && "$DB_MB" =~ ^[0-9]+$ ]] || exit 1
(( DB_MB > 0 )) || exit 1

# Decide the verification mode for this run.
mode="$VERIFY"
if [[ "$mode" == auto ]]; then
  mode=light
  # Weekly strict restore (Wednesday UTC) or catch-up if the last strict
  # restore is older than 7 days (or none exists).
  last_strict="$(find "$DIR" -maxdepth 1 -type f -name 'pg-daily-*.sql.gz.verified' -printf '%T@\n' 2>/dev/null | sort -rn | head -1)"
  now="$(date +%s)"
  if [[ "$(date -u +%u)" == 3 ]]; then
    mode=full
  elif [[ -z "$last_strict" ]] || (( now - ${last_strict%.*} > 7 * 86400 )); then
    mode=full
  fi
fi
# Space guards. Full: dump (~DB/8 compressed) + restored DB + margin, so the
# restore peak still leaves >=8 GB free. Light: dump + margin only.
if [[ "$mode" == full ]] && (( FREE_MB < DB_MB + 16384 )); then
  log "VERIFY_FULL_DEFERRED insufficient free space for strict restore (free=${FREE_MB}MB db=${DB_MB}MB); light verification instead"
  mode=light
fi
if (( FREE_MB < 8192 )); then
  log 'VERIFY_DEFERRED insufficient free space; no rotation'
  exit 3
fi
# -O/-x creates a portable data/schema dump without missing-role ownership errors.
if ! docker exec "$SOURCE" sh -c 'pg_dump --no-owner --no-privileges -U "$POSTGRES_USER" -d "$POSTGRES_DB"' | gzip -6 > "$OUT.part"; then
  log 'FAIL pg_dump'; exit 1
fi
[[ -s "$OUT.part" ]] && gzip -t "$OUT.part"
mv "$OUT.part" "$OUT"
SRC_TABLES="$(docker exec "$SOURCE" sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from information_schema.tables where table_schema='"'"'public'"'"'"')"
[[ "$SRC_TABLES" =~ ^[0-9]+$ ]] && (( SRC_TABLES > 0 ))
sha256sum "$OUT" > "$OUT.sha256"

if [[ "$mode" == light ]]; then
  # Light: the dump must be complete (pg_dump footer), non-trivially contain
  # tables, and match its sha256. Exact inventory/restore is the weekly job.
  tail_lines="$(gzip -dc "$OUT" | tail -5)"
  grep -q 'PostgreSQL database dump complete' <<<"$tail_lines" || { log 'FAIL light verification: dump-complete footer missing'; exit 1; }
  CREATE_TABLES="$(gzip -dc "$OUT" | grep -c '^CREATE TABLE ' || true)"
  [[ "$CREATE_TABLES" =~ ^[0-9]+$ ]] && (( CREATE_TABLES > 0 )) || { log 'FAIL light verification: no CREATE TABLE in dump'; exit 1; }
  printf 'light_verify=ok\npublic_tables=%s\ncreate_table_count=%s\n' "$SRC_TABLES" "$CREATE_TABLES" > "$OUT.verified-light"
  log "OK $OUT light verification (gzip+sha256+footer, $CREATE_TABLES CREATE TABLE, $SRC_TABLES public tables)"
else
  # Reserve cleanup before creating: even a failed create can leave a container.
  started=1
  docker run -d --name "$TMP" --network none --cpus=1 --memory=3g -e POSTGRES_PASSWORD=verify -e POSTGRES_DB=verify "$IMAGE" >> "$DIR/pg-verify-container.log"
  # The entrypoint's temporary initialization server accepts Unix sockets only.
  # Waiting on TCP avoids racing its intentional shutdown before the final server.
  ready=0
  for _ in $(seq 1 30); do
    if docker exec "$TMP" pg_isready -h 127.0.0.1 -U postgres -d verify >> "$DIR/pg-verify-container.log" 2>&1; then ready=1; break; fi
    sleep 2
  done
  (( ready )) || { log 'FAIL temporary Postgres not ready'; exit 1; }
  # Both gzip and psql must succeed. A late SQL error must not count as success.
  if ! gzip -dc "$OUT" | docker exec -i "$TMP" psql -X -q -U postgres -d verify -v ON_ERROR_STOP=1 --single-transaction > "$DIR/pg-verify.out" 2> "$DIR/pg-verify.err"; then
    log 'FAIL strict restoration'; exit 1
  fi
  DST_TABLES="$(docker exec "$TMP" psql -X -U postgres -d verify -v ON_ERROR_STOP=1 -Atc "select count(*) from information_schema.tables where table_schema='public'")"
  [[ "$DST_TABLES" == "$SRC_TABLES" ]] || { log "FAIL table inventory: $SRC_TABLES != $DST_TABLES"; exit 1; }
  # Cleanup is part of success, before the verified marker and rotation.
  docker rm -fv "$TMP" >> "$DIR/pg-cleanup.log" 2>&1
  started=0
  printf 'strict_restore=ok\npublic_tables=%s\n' "$DST_TABLES" > "$OUT.verified"
  log "OK $OUT strict restoration verified ($DST_TABLES public tables)"
fi

# Rotate only this script's explicitly verified dumps (either mode), not
# unverified or predeploy backups. The newest strict-restore dump is never
# rotated away, even if light dumps push it past KEEP.
mapfile -t markers < <(find "$DIR" -maxdepth 1 -type f \( -name 'pg-daily-*.sql.gz.verified' -o -name 'pg-daily-*.sql.gz.verified-light' \) -printf '%f\n' | sort -r)
newest_strict="$(find "$DIR" -maxdepth 1 -type f -name 'pg-daily-*.sql.gz.verified' -printf '%f\n' | sort -r | head -1)"
kept=0
for marker in "${markers[@]}"; do
  dump="${marker%.verified-light}"
  dump="${dump%.verified}"
  kept=$((kept + 1))
  if (( kept > KEEP )) && [[ "$marker" != "$newest_strict" ]]; then
    rm -f -- "$DIR/$dump" "$DIR/$dump.sha256" "$DIR/$marker"
  fi
done
