"""Lote de recomendaciones SWR fechado.

Producción: el lote tardaba 10,8-47,9 s y la pantalla corta a los 8 s
sin reintento, así que en frío caía a la copia local o a no disponible.
El lote se calcula una vez por (tenant, idioma, conjunto): fresco 120 s,
vencido se sirve fechado (as_of + stale) mientras un hilo refresca, y en
frío los concurrentes comparten un solo cálculo.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import recommendations as routes
from app.models.entities import Base, Company


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = f"tenant-rec-{uuid4().hex[:8]}"
        for ticker in ("AAA", "BBB"):
            session.add(Company(
                ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
                company_type="listed", valuation_model="dcf",
            ))
        session.commit()
        yield session


def _fake_engine(monkeypatch, *, score=1):
    calls = []

    def fake(db_, companies, language=None):
        calls.append([c.ticker for c in companies])
        return {
            c.ticker: SimpleNamespace(
                to_dict=lambda ticker=c.ticker: {"ticker": ticker, "score": score},
            )
            for c in companies
        }

    monkeypatch.setattr(routes, "recommend_for_companies", fake)
    return calls


def test_fresh_batch_served_from_memory_same_set_any_order(db, monkeypatch):
    calls = _fake_engine(monkeypatch)
    first = routes.recommendations(tickers="AAA,BBB", db=db)
    second = routes.recommendations(tickers="BBB,AAA", db=db)
    assert len(calls) == 1
    assert first["stale"] is False and second["stale"] is False
    assert first["as_of"] == second["as_of"]
    assert set(second["items"]) == {"AAA", "BBB"}


def test_expired_batch_served_dated_while_background_refreshes(db, monkeypatch):
    calls = _fake_engine(monkeypatch, score=1)
    first = routes.recommendations(tickers="AAA,BBB", db=db)
    spawned = []
    monkeypatch.setattr(routes, "_batch_spawn", spawned.append)
    monkeypatch.setattr(routes, "_batch_session", lambda: Session(db.get_bind()))
    monkeypatch.setattr(routes, "_BATCH_TTL_S", -1.0)
    _fake_engine(monkeypatch, score=2)

    stale = routes.recommendations(tickers="AAA,BBB", db=db)
    # Copia inmediata fechada: ni espera al motor ni se disfraza de fresca.
    assert stale["stale"] is True
    assert stale["as_of"] == first["as_of"]
    assert stale["items"]["AAA"]["score"] == 1
    assert len(spawned) == 1
    assert len(calls) == 1

    spawned[0]()
    monkeypatch.setattr(routes, "_BATCH_TTL_S", 120.0)
    refreshed = routes.recommendations(tickers="AAA,BBB", db=db)
    assert refreshed["stale"] is False
    assert refreshed["items"]["AAA"]["score"] == 2
    assert refreshed["as_of"] >= first["as_of"]


def test_failed_refresh_keeps_dated_copy_and_backs_off(db, monkeypatch):
    _fake_engine(monkeypatch)
    routes.recommendations(tickers="AAA", db=db)
    spawned = []
    monkeypatch.setattr(routes, "_batch_spawn", spawned.append)

    def broken_session():
        raise RuntimeError("motor caído")

    monkeypatch.setattr(routes, "_batch_session", broken_session)
    monkeypatch.setattr(routes, "_BATCH_TTL_S", -1.0)
    assert routes.recommendations(tickers="AAA", db=db)["stale"] is True
    spawned[0]()
    # La copia fechada sigue sirviéndose y no se relanza en bucle.
    again = routes.recommendations(tickers="AAA", db=db)
    assert again["stale"] is True
    assert set(again["items"]) == {"AAA"}
    assert len(spawned) == 1


def test_without_tenant_never_cached(db, monkeypatch):
    calls = _fake_engine(monkeypatch)
    db.info.pop("tenant_id", None)
    routes.recommendations(tickers="AAA", db=db)
    routes.recommendations(tickers="AAA", db=db)
    assert len(calls) == 2


def test_concurrent_cold_batch_computes_once(db, monkeypatch, tmp_path):
    # Una sola BD compartida entre hilos (SQLite en memoria es por conexión).
    engine = create_engine(
        f"sqlite:///{tmp_path}/rec-batch.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    tenant = f"tenant-rec-{uuid4().hex[:8]}"
    with Session(engine) as seed:
        for ticker in ("AAA", "BBB"):
            seed.add(Company(
                ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
                company_type="listed", valuation_model="dcf",
            ))
        seed.commit()
    calls = []
    gate = threading.Event()
    original = routes.recommend_for_companies

    def slow(db_, companies, language=None):
        calls.append(1)
        gate.wait(timeout=5)
        return {
            c.ticker: SimpleNamespace(to_dict=lambda ticker=c.ticker: {"ticker": ticker})
            for c in companies
        }

    monkeypatch.setattr(routes, "recommend_for_companies", slow)
    results = []

    def load():
        with Session(engine) as session:
            session.info["tenant_id"] = tenant
            results.append(routes.recommendations(tickers="AAA,BBB", db=session))

    threads = [threading.Thread(target=load) for _ in range(5)]
    for thread in threads:
        thread.start()
    threading.Event().wait(0.5)
    gate.set()
    for thread in threads:
        thread.join(timeout=10)
    assert len(results) == 5
    assert all(set(r["items"]) == {"AAA", "BBB"} for r in results)
    assert len(calls) == 1
    assert original is not slow
