"""Atomic admission of new KPI work, using the installed Dramatiq Redis wire format.

Retries/promotions retain their normal broker path: admission must never discard
an already accepted job. Ready and delayed hashes include unacknowledged work.
"""
from __future__ import annotations

import os
from uuid import uuid4

from dramatiq.brokers.redis import RedisBroker


class QueueCapacityError(RuntimeError):
    """The document must remain deferred in Postgres, not be dropped."""


def max_pending() -> int:
    try:
        return max(1, int(os.getenv("KPI_QUEUE_MAX_PENDING", "100")))
    except ValueError:
        return 100


_ADMIT = """
local now = tonumber(redis.call('time')[1])
redis.call('zremrangebyscore', KEYS[4], '-inf', now - 61)
if redis.call('zcount', KEYS[4], now - 60, '+inf') == 0 then return -1 end
local depth = redis.call('hlen', KEYS[1]) + redis.call('hlen', KEYS[2])
if depth >= tonumber(ARGV[1]) then return 0 end
redis.call('hset', KEYS[1], ARGV[2], ARGV[3])
redis.call('rpush', KEYS[3], ARGV[2])
return 1
"""


class BoundedRedisBroker(RedisBroker):
    def __init__(self, *args, **kwargs):
        # Mantenimiento en cada comando (no el 0,1 % por defecto de
        # Dramatiq): el mantenimiento es lo unico que devuelve a su cola
        # los mensajes sin ack de un consumidor muerto, y solo corre
        # sobre la cola del comando que lo dispara. En colas lentas
        # (knowledge: un fetch por documento, ~2 min) el 0,1 % esperado
        # son ~1.000 fetches: medido el 16-dic-2026, 5 fuentes de
        # biblioteca quedaron huerfanas en ``processing`` entre 24 min y
        # 2 h tras reinicios del worker en despliegues, sin volver a la
        # cola. El coste por comando es un zrangebyscore sobre los
        # heartbeats (decenas) dentro del mismo Lua de dispatch; las
        # claves de ack solo se escanean si hay consumidores muertos.
        kwargs.setdefault("maintenance_chance", 1_000_000)
        super().__init__(*args, **kwargs)

    def consume(self, queue_name, **kwargs):
        # Todo consumidor renueva el lease de su cola (consumer_health):
        # healthcheck por servicio y "sin consumidor" medible en el
        # watchdog para cualquier cola, no solo kpis. El refresco es
        # acotado y fail-open: nunca rompe ni frena el consumo.
        from app.workers.consumer_health import LeaseConsumer

        consumer = super().consume(queue_name, **kwargs)
        return LeaseConsumer(consumer, self.client, self.namespace, self.broker_id, queue_name)

    def enqueue(self, message, *, delay=None):
        # DQ promotions carry eta; retry messages carry retries. Neither is
        # new ingestion, and blocking either would lose accepted work.
        if (message.queue_name != "kpis" or delay is not None
                or "retries" in message.options or "eta" in message.options):
            return super().enqueue(message, delay=delay)
        message = message.copy(options={"redis_message_id": str(uuid4())})
        self.emit_before("enqueue", message, delay)
        base = f"{self.namespace}:kpis"
        admitted = self.client.eval(
            _ADMIT, 4, f"{base}.msgs", f"{base}.DQ.msgs", base, f"{base}:consumers",
            max_pending(), message.options["redis_message_id"], message.encode(),
        )
        if admitted == -1:
            raise QueueCapacityError("Sin consumidor KPI activo; documento diferido")
        if not admitted:
            raise QueueCapacityError("La cola KPI esta llena; documento diferido")
        self.emit_after("enqueue", message, delay)
        return message
