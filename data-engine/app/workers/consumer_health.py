"""Lease de consumidor por cola: prueba de polling, no solo de proceso vivo.

Motivo (P5, dic-2026): el healthcheck de casi todos los workers era
"PID 1 es dramatiq + Redis responde". Un hilo consumidor colgado o muerto
dejaba el contenedor en verde y la cola acumulando en silencio hasta que
el watchdog de colas alertaba por atasco (>=15 min de cabeza vieja). Solo
``kpis`` tenia lease de consumidor (su admision atomica lo exige).

Ahora todo consumidor renueva un lease por cola en Redis
(``<namespace>:<cola>:consumers``, zset token -> instante del ultimo poll
con exito, tiempo de Redis como autoridad entre procesos):

- El healthcheck de cada servicio worker exige el lease fresco de SU
  token local para cada cola que consume: otro worker vivo no lo pasa.
- El watchdog de colas puede afirmar "sin consumidor" en cualquier cola
  (antes solo en ``kpis``; el resto era "no medido").

Esto mide polling del consumidor, no progreso de tareas: una cola con
consumidor fresco y cabeza vieja sigue siendo atasco para el watchdog.
Con prefetch lleno el consumidor de Dramatiq sigue iterando (devuelve
None), asi que un worker ocupado con jobs largos renueva igual.

Fiabilidad del propio lease (nunca debe romper el consumo):

- Refresco acotado a 1 cada ``REFRESH_SECONDS`` por consumidor: en colas
  con mucho trafico no se anaden 2 round-trips a Redis por mensaje.
- Fail-open: si renovar el lease o escribir el token falla, el mensaje
  ya obtenido se entrega igual y se loguea; el lease caduca y el
  healthcheck/watchdog lo hacen visible. Para ``kpis`` la admision se
  difiere (no se pierde trabajo) hasta que el lease vuelva.
- Un poll que falla NO renueva: la excepcion del consumidor se propaga
  sin tocar el lease.

El token es el ``broker_id`` del proceso y se guarda en un fichero local
(``TOKEN_PATH``) para atar el healthcheck a ESTE contenedor. Los compose
corren ``--processes 1``; con varios procesos por contenedor el fichero
guardaria el token del ultimo en renovar y el healthcheck podria dar
falso negativo si ese proceso muere y otro sigue consumiendo.
"""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

logger = logging.getLogger(__name__)

LEASE_SECONDS = 60
REFRESH_SECONDS = 15.0
TOKEN_PATH = Path("/tmp/gerarai-consumer-id")


def consumer_key(namespace: str, queue: str) -> str:
    return f"{namespace}:{queue}:consumers"


def healthy(client, namespace: str, token: str, queue: str = "kpis") -> bool:
    score = client.zscore(consumer_key(namespace, queue), token)
    return score is not None and float(score) >= int(client.time()[0]) - LEASE_SECONDS


class LeaseConsumer:
    """Envuelve el consumidor nativo renovando el lease de su cola."""

    def __init__(self, consumer, client, namespace: str, token: str, queue: str):
        self.consumer = consumer
        self.client = client
        self.namespace = namespace
        self.token = token
        self.queue = queue
        self._last_refresh = 0.0

    def __getattr__(self, name):
        return getattr(self.consumer, name)

    def __iter__(self):
        return self

    def __next__(self):
        message = next(self.consumer)  # Un poll fallido no renueva el lease.
        self._refresh()
        return message

    def _refresh(self) -> None:
        now = time.monotonic()
        if now - self._last_refresh < REFRESH_SECONDS:
            return
        # Se marca el intento antes de tocar Redis: un Redis lento o caido
        # no convierte cada poll en un reintento de lease.
        self._last_refresh = now
        try:
            self.client.zadd(
                consumer_key(self.namespace, self.queue),
                {self.token: int(self.client.time()[0])},
            )
            # El token local ata el healthcheck a ESTE worker, no a otro host.
            if not TOKEN_PATH.exists() or TOKEN_PATH.read_text() != self.token:
                TOKEN_PATH.write_text(self.token)
        except Exception:  # noqa: BLE001 - el lease nunca rompe el consumo
            logger.warning(
                "consumer_health: no se pudo renovar el lease de la cola %s",
                self.queue, exc_info=True,
            )

    def close(self):
        try:
            self.client.zrem(consumer_key(self.namespace, self.queue), self.token)
        except Exception:  # noqa: BLE001 - cerrar nunca debe fallar por el lease
            logger.warning(
                "consumer_health: no se pudo revocar el lease de la cola %s",
                self.queue, exc_info=True,
            )
        finally:
            self.consumer.close()


def main(argv: list[str] | None = None) -> int:
    """Healthcheck: lease fresco del token local en cada cola pedida.

    Uso: ``python -m app.workers.consumer_health <cola> [<cola> ...]``.
    Sin colas, o sin token local, o con cualquier lease caducado: 1.
    """
    queues = list(sys.argv[1:] if argv is None else argv)
    if not queues:
        return 1
    import redis

    from app.core.config import get_settings
    from app.core.redis_retry import no_retry

    try:
        client = redis.Redis.from_url(
            get_settings().redis_url, socket_connect_timeout=3, socket_timeout=3, retry=no_retry(),
        )
        token = TOKEN_PATH.read_text()
        return 0 if all(healthy(client, "dramatiq", token, queue) for queue in queues) else 1
    except Exception:  # noqa: BLE001 - healthcheck fail-closed
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
