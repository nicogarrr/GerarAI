"""GET/HEAD no pasan por la cola de admision (#6230); las mutaciones si."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core import db_admission
from app.core.db_admission import AdmissionGate, AdmissionLease, admit_database_request


def _request(method):
    return SimpleNamespace(method=method)


async def _admit(request, principal=None):
    """Entra en la dependencia como lo hace FastAPI; devuelve (generador, valor)."""
    gen = admit_database_request(principal=principal, request=request)
    return gen, await gen.__anext__()


async def _close(gen):
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()


@pytest.fixture
def gate(monkeypatch):
    g = AdmissionGate(1, 1, wait_seconds=0.02)
    monkeypatch.setattr(db_admission, "request_gate", lambda: g)
    return g


@pytest.mark.parametrize("method", ["GET", "HEAD", "get", "Head"])
def test_reads_skip_the_queue_even_when_the_gate_is_saturated(gate, method):
    async def scenario():
        async with gate.slot("anonymous"):
            assert gate.active == 1
            gen, lease = await _admit(_request(method))
            assert lease is None
            assert gate.active == 1 and gate.pending == 0
            await _close(gen)
        assert gate.active == 0
    asyncio.run(scenario())


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "post"])
def test_mutations_take_a_slot_and_release_it(gate, method):
    async def scenario():
        gen, lease = await _admit(_request(method))
        assert isinstance(lease, AdmissionLease)
        assert gate.active == 1
        await _close(gen)
        assert gate.active == 0 and gate.tenants == {}
    asyncio.run(scenario())


def test_mutation_is_rejected_when_the_gate_is_saturated(gate):
    async def scenario():
        async with gate.slot("anonymous"):
            gen = admit_database_request(principal=None, request=_request("POST"))
            with pytest.raises(HTTPException):
                await gen.__anext__()
    asyncio.run(scenario())


def test_read_never_takes_a_slot_so_a_read_burst_cannot_starve_a_write(gate):
    async def scenario():
        gens = [(await _admit(_request("GET")))[0] for _ in range(20)]
        assert gate.active == 0
        gen, lease = await _admit(_request("POST"))
        assert lease is not None and gate.active == 1
        await _close(gen)
        for g in gens:
            await _close(g)
    asyncio.run(scenario())


def test_without_a_request_the_gate_still_applies(gate):
    async def scenario():
        gen = admit_database_request(principal=None, request=None)
        lease = await gen.__anext__()
        assert isinstance(lease, AdmissionLease) and gate.active == 1
        await _close(gen)
        assert gate.active == 0
    asyncio.run(scenario())


def _post(path):
    return SimpleNamespace(method="POST", url=SimpleNamespace(path=path))


@pytest.mark.parametrize("path", [
    "/api/search", "/api/screeners/run",
])
def test_read_only_posts_skip_the_queue_when_saturated(gate, path):
    """Busqueda universal y runs de screener no retienen slot (el 429 de QA)."""
    async def scenario():
        async with gate.slot("anonymous"):
            gen, lease = await _admit(_post(path))
            assert lease is None
            assert gate.active == 1 and gate.pending == 0
            await _close(gen)
    asyncio.run(scenario())


@pytest.mark.parametrize("path", [
    "/api/screeners/screens", "/api/screeners/custom-metrics",
    "/api/portfolio/trades", "/api/search/other", "/api/screeners/screens/x/run",
    "/api/screeners/screens/12/run",  # run_saved escribe matches y alertas
])
def test_other_posts_still_take_a_slot(gate, path):
    async def scenario():
        gen, lease = await _admit(_post(path))
        assert isinstance(lease, AdmissionLease) and gate.active == 1
        await _close(gen)
        assert gate.active == 0
    asyncio.run(scenario())


def test_many_concurrent_searches_never_hit_the_tenant_cap(gate):
    async def scenario():
        gens = [(await _admit(_post("/api/search")))[0] for _ in range(40)]
        assert gate.active == 0
        for g in gens:
            await _close(g)
    asyncio.run(scenario())


@pytest.mark.parametrize("method", ["PUT", "DELETE", "PATCH", "put"])
@pytest.mark.parametrize("path", ["/api/search", "/api/screeners/run"])
def test_whitelisted_paths_with_other_verbs_are_mutations(gate, method, path):
    async def scenario():
        request = SimpleNamespace(method=method, url=SimpleNamespace(path=path))
        gen, lease = await _admit(request)
        assert isinstance(lease, AdmissionLease) and gate.active == 1
        await _close(gen)
    asyncio.run(scenario())
