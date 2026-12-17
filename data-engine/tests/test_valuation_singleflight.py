"""Singleflight de valoracion: duplicados en vuelo, una sola pasada.

La pestana Valoracion pide /api/valuation/{ticker} y
.../what-to-believe a la vez; cada uno recalculaba el motor entero.
Sin TTL: una llamada posterior a que el vuelo aterrice recalcula.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from app.services import valuation_singleflight as mod


class _Db:
    def __init__(self, tenant=1):
        self.info = {"tenant_id": tenant}
        self.rollbacks = 0

    def get_bind(self):
        return "bind"

    def rollback(self):
        self.rollbacks += 1


def _wait_until(predicate, timeout=10):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def _company(cid=7):
    return SimpleNamespace(id=cid, ticker="ASTS")


def test_concurrent_duplicates_compute_once(monkeypatch):
    calls = []
    started = threading.Event()
    release = threading.Event()

    def compute(self, db, company):
        calls.append(company.id)
        started.set()
        assert release.wait(timeout=10)
        return {"status": "ok", "value": 42}

    monkeypatch.setattr(mod.ValuationService, "value_company", compute)
    results = {}
    dbs = [_Db() for _ in range(3)]
    threads = [
        threading.Thread(
            target=lambda n=n: results.__setitem__(
                n, mod.value_company_singleflight(dbs[n], _company())),
        )
        for n in range(3)
    ]
    threads[0].start()
    assert started.wait(timeout=10)
    for thread in threads[1:]:
        thread.start()
    # Los dos que esperan ya se unieron al vuelo (soltaron su conexion).
    _wait_until(lambda: sum(db.rollbacks for db in dbs) >= 2)
    release.set()
    for thread in threads:
        thread.join(timeout=10)
    assert calls == [7]
    assert results == {n: {"status": "ok", "value": 42} for n in range(3)}
    # Copias independientes: anotar una no pisa las demas.
    results[0]["value"] = 0
    assert results[1]["value"] == 42


def test_no_cache_after_flight_lands(monkeypatch):
    calls = []

    def compute(self, db, company):
        calls.append(1)
        return {"n": len(calls)}

    monkeypatch.setattr(mod.ValuationService, "value_company", compute)
    assert mod.value_company_singleflight(_Db(), _company()) == {"n": 1}
    assert mod.value_company_singleflight(_Db(), _company()) == {"n": 2}


def test_other_tenant_or_company_does_not_join_flight(monkeypatch):
    calls = []
    started = threading.Event()
    release = threading.Event()

    def compute(self, db, company):
        calls.append((db.info["tenant_id"], company.id))
        started.set()
        assert release.wait(timeout=10)
        return {"tenant": db.info["tenant_id"], "company": company.id}

    monkeypatch.setattr(mod.ValuationService, "value_company", compute)
    results = {}
    jobs = [(1, 7), (2, 7), (1, 8)]
    threads = [
        threading.Thread(
            target=lambda t=t, c=c: results.__setitem__(
                (t, c), mod.value_company_singleflight(_Db(t), _company(c))),
        )
        for t, c in jobs
    ]
    for thread in threads:
        thread.start()
    assert started.wait(timeout=10)
    release.set()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(calls) == [(1, 7), (1, 8), (2, 7)]
    assert results[(2, 7)] == {"tenant": 2, "company": 7}


def test_leader_failure_waiter_retries_with_own_session(monkeypatch):
    calls = []
    started = threading.Event()
    release = threading.Event()

    def compute(self, db, company):
        calls.append(1)
        if len(calls) == 1:
            started.set()
            assert release.wait(timeout=10)
            raise RuntimeError("motor caido")
        return {"status": "ok"}

    monkeypatch.setattr(mod.ValuationService, "value_company", compute)
    outcomes = {}

    def run(name):
        try:
            outcomes[name] = mod.value_company_singleflight(_Db(), _company())
        except RuntimeError:
            outcomes[name] = "error"

    leader = threading.Thread(target=run, args=("leader",))
    leader.start()
    assert started.wait(timeout=10)
    waiter = threading.Thread(target=run, args=("waiter",))
    waiter.start()
    _wait_until(lambda: len(mod._flights) == 1)
    time.sleep(0.05)  # el waiter ya espera en el vuelo, no llega tarde
    release.set()
    leader.join(timeout=10)
    waiter.join(timeout=10)
    assert outcomes == {"leader": "error", "waiter": {"status": "ok"}}
    assert len(calls) == 2


def test_single_caller_error_propagates(monkeypatch):
    def compute(self, db, company):
        raise RuntimeError("motor caido")

    monkeypatch.setattr(mod.ValuationService, "value_company", compute)
    with pytest.raises(RuntimeError, match="motor caido"):
        mod.value_company_singleflight(_Db(), _company())
    assert mod._flights == {}
