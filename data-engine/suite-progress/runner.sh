#!/bin/bash
# Corre chunks pendientes hasta agotar el presupuesto de segundos ($1, defecto 100).
cd "$(dirname "$0")/.."
BUDGET=${1:-100}
START=$SECONDS
DONE=suite-progress/done.txt
touch $DONE
for i in $(seq -w 0 326); do
  c="suite-chunk-$i"
  [ -f "$c" ] || continue
  grep -qx "$c" $DONE && continue
  raw=$(cat "$c" | xargs .venv/bin/pytest -p no:cacheprovider --no-header 2>&1 | grep -E "[0-9]+ (passed|failed|error)" | tail -1)
  [ -z "$raw" ] && raw="SIN-RESUMEN"
  echo "$c :: $raw" >> suite-progress/results.txt
  echo "$c" >> $DONE
  echo "$c :: $raw"
  [ $((SECONDS-START)) -gt $BUDGET ] && break
done
echo "done_count=$(wc -l < $DONE)"
