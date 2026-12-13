"""Informe privado de colas. En data-engine con REDIS_URL: python -m scripts.queue_snapshot

Un GET del último tick. Sin sondear el broker, provocar un tick o leer mensajes.
depth incluye los diferidos (delayed) y las reservas pendientes de confirmación;
in_flight cuenta reservas de workers con heartbeat, no trabajos acabados.
ready_age_seconds: segundos desde la primera observación en la ventana ready;
null si no hay cabeza y 0 si se acaba de observar. No mide duración del actor.
Sin muestra reciente y completa devuelve 2, no una colección de ceros.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from typing import Any

import redis

from app.core.redis_retry import no_retry
from app.services.queue_watchdog import QUEUE_WATCHDOG_RESULT_KEY, QUEUE_WATCHDOG_RESULT_TTL_SECONDS


def read_snapshot(client: Any, *, now: float | None = None) -> dict[str, Any]:
    raw = client.get(QUEUE_WATCHDOG_RESULT_KEY)
    if not raw:
        raise ValueError("sin muestra")
    data = json.loads(raw)
    ts = data["ts"]
    age = (time.time() if now is None else now) - ts
    if not math.isfinite(age) or age < -60 or age > QUEUE_WATCHDOG_RESULT_TTL_SECONDS:
        raise ValueError("muestra caducada o reloj inválido")
    metrics = data["queue_metrics"]
    if not isinstance(metrics, dict) or not metrics or len(metrics) != data["queues"]:
        raise ValueError("muestra incompleta")
    queues = {}
    for name, row in metrics.items():
        if not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", name):
            raise ValueError("cola inválida")
        # Lista cerrada: nunca imprimir campos extra que otro productor añada.
        counts = {key: row[key] for key in ("depth", "delayed", "in_flight", "deadletter")}
        if any(type(n) is not int or n < 0 for n in counts.values()) or counts["delayed"] > counts["depth"]:
            raise ValueError("contador inválido")
        ready = row["ready_age_seconds"]
        if ready is not None and (type(ready) not in (int, float) or not math.isfinite(ready) or ready < 0):
            raise ValueError("edad inválida")
        queues[name] = {**counts, "ready_age_seconds": ready}
    return {"ts": ts, "sample_age_seconds": max(0.0, age), "queues": queues}


def main() -> int:
    try:
        with redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=1,
                            socket_timeout=1, retry=no_retry()) as client:
            snapshot = read_snapshot(client)
    except (redis.RedisError, OSError, KeyError, TypeError, ValueError, OverflowError):
        print("Sin muestra válida y reciente del watchdog. Comprueba Redis y el último tick.", file=sys.stderr)
        return 2
    print(json.dumps(snapshot, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
