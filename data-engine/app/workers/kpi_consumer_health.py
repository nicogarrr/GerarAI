"""Compatibilidad: el lease de consumidor de ``kpis`` vive en consumer_health.

La admision atomica de KPI (bounded_broker) y los healthchecks antiguos
importan de aqui; el mecanismo se generalizo a todas las colas en
``app.workers.consumer_health`` con la misma clave Redis para ``kpis``
(``<namespace>:kpis:consumers``), sin cambio de formato ni de TTL.
"""
from __future__ import annotations

from app.workers import consumer_health
from app.workers.consumer_health import LEASE_SECONDS, TOKEN_PATH, LeaseConsumer

__all__ = [
    "LEASE_SECONDS",
    "TOKEN_PATH",
    "KPIConsumer",
    "consumer_key",
    "healthy",
    "main",
]


def consumer_key(namespace: str) -> str:
    return consumer_health.consumer_key(namespace, "kpis")


def healthy(client, namespace: str, token: str) -> bool:
    return consumer_health.healthy(client, namespace, token, "kpis")


class KPIConsumer(LeaseConsumer):
    def __init__(self, consumer, client, namespace: str, token: str):
        super().__init__(consumer, client, namespace, token, "kpis")


def main() -> int:
    return consumer_health.main(["kpis"])


if __name__ == "__main__":
    raise SystemExit(main())
