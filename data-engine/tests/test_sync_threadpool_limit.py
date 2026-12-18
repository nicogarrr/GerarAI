"""El threadpool síncrono no puede superar la capacidad del pool de BD.

AnyIO deja 40 hilos síncronos por proceso; el pool HTTP es 10+5 por
proceso uvicorn y las lecturas no pasan por la cola de admisión. Sin
este límite las peticiones que sobran esperan conexión dentro del
pool hasta el pool_timeout (503) y el exceso de hilos CPU retrasa las
sondas de salud de 1 s (``down`` falso con Postgres sano).
"""

import asyncio
from types import SimpleNamespace

from app.core.sync_threadpool import (
    apply_sync_threadpool_limit,
    sync_threadpool_tokens,
)


def test_tokens_siguen_al_pool_base_de_produccion():
    # docker-compose.prod.yml: DB_POOL_SIZE=10 por proceso uvicorn.
    assert sync_threadpool_tokens(10, environ={}) == 10


def test_tokens_con_suelo_y_techo():
    # Pool diminuto (tests/dev): suelo para peticiones sin DB.
    assert sync_threadpool_tokens(1, environ={}) == 4
    # Pool enorme: nunca más hilos que el defecto histórico de AnyIO.
    assert sync_threadpool_tokens(200, environ={}) == 40


def test_override_del_operador_manda():
    assert sync_threadpool_tokens(10, environ={"SYNC_THREADPOOL_TOKENS": "16"}) == 16
    assert sync_threadpool_tokens(10, environ={"SYNC_THREADPOOL_TOKENS": " 2 "}) == 2


def test_override_ilegible_no_cuelga_el_threadpool():
    # 0/negativo/texto: fail-safe al cálculo, nunca 0 tokens.
    for raw in ("0", "-3", "muchos", ""):
        assert sync_threadpool_tokens(10, environ={"SYNC_THREADPOOL_TOKENS": raw}) == 10


def test_apply_fija_el_limitador_de_anyio(monkeypatch):
    monkeypatch.delenv("SYNC_THREADPOOL_TOKENS", raising=False)

    async def scenario():
        from anyio import to_thread

        limiter = to_thread.current_default_thread_limiter()
        original = limiter.total_tokens
        try:
            tokens = apply_sync_threadpool_limit(SimpleNamespace(db_pool_size=10))
            assert tokens == 10
            assert limiter.total_tokens == 10
        finally:
            limiter.total_tokens = original

    asyncio.run(scenario())
