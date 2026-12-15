"""short_async_redis: cliente async COMPARTIDO con pool para las guardas.

rate_limit (dos sitios) y replay llevaban copiado el mismo bloque: cliente
redis.asyncio con timeouts 1.0/1.5 y retry=no_retry_async(), uso, y cierre
con aclose() en finally. Vive ahora en core/redis_client.py. Se fija su
contrato y que los dos modulos no reintroducen su copia.

El cliente ya no es de vida corta: cada peticion privada pasa dos guardas
(nonce + rate-limit) y crear/cerrar cliente+pool+conexion TCP en cada una
era churn de preflight bajo fan-out SSR. Se reusa un pool acotado por
(URL, event loop) y salir del contexto no lo cierra.
"""

import asyncio
from pathlib import Path

import pytest

from app.core.redis_client import (
    GUARD_POOL_MAX_CONNECTIONS,
    reset_short_async_redis_cache,
    short_async_redis,
)


class _FakeClient:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture()
def fake(monkeypatch):
    calls: list[tuple[str, dict]] = []
    clients: list[_FakeClient] = []

    def _from_url(url, **kwargs):
        calls.append((url, kwargs))
        client = _FakeClient()
        clients.append(client)
        return client

    import redis.asyncio as redis_async

    monkeypatch.setattr(redis_async, "from_url", _from_url)
    reset_short_async_redis_cache()
    yield clients, calls
    reset_short_async_redis_cache()


def test_parametros_y_sin_cierre_al_salir(fake):
    clients, calls = fake

    async def _run():
        async with short_async_redis("redis://guardia:6379/0") as got:
            assert got is clients[0]

    asyncio.run(_run())
    assert len(calls) == 1
    url, kwargs = calls[0]
    assert url == "redis://guardia:6379/0"
    assert kwargs["socket_connect_timeout"] == 1.0
    assert kwargs["socket_timeout"] == 1.5
    assert "retry" in kwargs
    assert kwargs["max_connections"] == GUARD_POOL_MAX_CONNECTIONS
    assert kwargs["health_check_interval"] == 30
    # El pool es compartido: salir del contexto no lo cierra.
    assert clients[0].closed is False


def test_reusa_el_mismo_cliente_en_el_mismo_loop(fake):
    clients, calls = fake

    async def _run():
        async with short_async_redis("redis://guardia:6379/0") as first:
            pass
        async with short_async_redis("redis://guardia:6379/0") as second:
            pass
        assert first is second

    asyncio.run(_run())
    # Dos guardas (nonce + rate-limit) = un solo cliente/pool, no dos.
    assert len(calls) == 1
    assert len(clients) == 1


def test_url_distinta_crea_otro_cliente(fake):
    clients, calls = fake

    async def _run():
        async with short_async_redis("redis://guardia:6379/0"):
            pass
        async with short_async_redis("redis://guardia:6379/1"):
            pass

    asyncio.run(_run())
    assert len(calls) == 2
    assert clients[0] is not clients[1]


def test_no_cierra_el_pool_si_el_cuerpo_lanza(fake):
    clients, calls = fake

    async def _run():
        with pytest.raises(RuntimeError, match="boom"):
            async with short_async_redis("redis://guardia:6379/0"):
                raise RuntimeError("boom")
        # La siguiente guarda reusa el pool: un fallo no tumba a las demas.
        async with short_async_redis("redis://guardia:6379/0") as got:
            assert got is clients[0]

    asyncio.run(_run())
    assert len(calls) == 1
    assert clients[0].closed is False


def test_las_guardas_usan_el_helper_sin_copias():
    root = Path(__file__).resolve().parents[1]
    for rel in ("app/core/rate_limit.py", "app/core/replay.py"):
        src = (root / rel).read_text(encoding="utf-8")
        assert "short_async_redis(redis_url)" in src, rel
        assert "redis.from_url(" not in src, rel
        assert "no_retry_async" not in src, rel
