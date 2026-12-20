"""Lote de recomendaciones SWR fechado + frío no bloqueante.

Producción: el lote tardaba 10,8-47,9 s y la pantalla corta a los 8 s
sin reintento, así que en frío la primera pasada caía a «el motor no
responde». Ahora ninguna request espera al motor entero: fresco 120 s
de memoria, vencido se sirve fechado (as_of + stale) mientras un hilo
refresca, y en frío se responde pending al instante y el hilo publica
parciales por trozos hasta completar.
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


def _capture_spawn(monkeypatch, db):
    """Captura el hilo de fondo para ejecutarlo a mano en el test."""
    spawned = []
    monkeypatch.setattr(routes, "_batch_spawn", spawned.append)
    monkeypatch.setattr(routes, "_batch_session", lambda: Session(db.get_bind()))
    return spawned


def _warm(db, monkeypatch, tickers="AAA,BBB", *, score=1):
    """Primera pasada en frío (pending) + cálculo de fondo completado."""
    calls = _fake_engine(monkeypatch, score=score)
    spawned = _capture_spawn(monkeypatch, db)
    cold = routes.recommendations(tickers=tickers, db=db)
    assert cold["pending"] is True
    assert cold["items"] == {}
    assert len(spawned) == 1
    spawned[0]()
    return calls, spawned


def test_cold_batch_answers_pending_instantly_then_serves_fresh(db, monkeypatch):
    calls, _spawned = _warm(db, monkeypatch)
    fresh = routes.recommendations(tickers="BBB,AAA", db=db)
    # Mismo conjunto en otro orden: memoria, sin recalcular.
    assert len(calls) == 1
    assert fresh["stale"] is False
    assert fresh["pending"] is False
    assert set(fresh["items"]) == {"AAA", "BBB"}
    assert fresh["computed"] == 2 and fresh["total"] == 2


def test_expired_batch_served_dated_while_background_refreshes(db, monkeypatch):
    _warm(db, monkeypatch, score=1)
    first = routes.recommendations(tickers="AAA,BBB", db=db)
    spawned = _capture_spawn(monkeypatch, db)
    monkeypatch.setattr(routes, "_BATCH_TTL_S", -1.0)
    _fake_engine(monkeypatch, score=2)

    stale = routes.recommendations(tickers="AAA,BBB", db=db)
    # Copia inmediata fechada: ni espera al motor ni se disfraza de fresca.
    assert stale["stale"] is True
    assert stale["pending"] is False
    assert stale["as_of"] == first["as_of"]
    assert stale["items"]["AAA"]["score"] == 1
    assert len(spawned) == 1

    spawned[0]()
    monkeypatch.setattr(routes, "_BATCH_TTL_S", 120.0)
    refreshed = routes.recommendations(tickers="AAA,BBB", db=db)
    assert refreshed["stale"] is False
    assert refreshed["items"]["AAA"]["score"] == 2
    assert refreshed["as_of"] >= first["as_of"]


def test_failed_refresh_keeps_dated_copy_and_backs_off(db, monkeypatch):
    _warm(db, monkeypatch, tickers="AAA")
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


def test_cold_failure_without_copy_declares_unavailable_not_empty(db, monkeypatch):
    spawned = []
    monkeypatch.setattr(routes, "_batch_spawn", spawned.append)

    def broken_session():
        raise RuntimeError("motor caído")

    monkeypatch.setattr(routes, "_batch_session", broken_session)
    cold = routes.recommendations(tickers="AAA,BBB", db=db)
    assert cold["pending"] is True
    spawned[0]()
    # Tras el fallo y dentro del backoff: unavailable declarado, no un
    # ranking vacío que se lea como «no sigues empresas».
    after = routes.recommendations(tickers="AAA,BBB", db=db)
    assert after["pending"] is False
    assert after["unavailable"] is True
    assert after["items"] == {}
    assert len(spawned) == 1


def test_cold_batch_publishes_useful_partial_by_chunks(db, monkeypatch):
    tickers = [f"T{i:02d}" for i in range(12)]
    for ticker in tickers:
        db.add(Company(
            ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
            company_type="listed", valuation_model="dcf",
        ))
    db.commit()
    seen_partial = []

    def fake(db_, companies, language=None):
        if seen_partial == [] and len(companies) == 2:
            # Segundo trozo en curso: la lectura concurrente ya sirve el
            # parcial del primero (10) como pending/partial fechado.
            seen_partial.append(routes.recommendations(
                tickers=",".join(tickers), db=db,
            ))
        return {
            c.ticker: SimpleNamespace(
                to_dict=lambda ticker=c.ticker: {"ticker": ticker},
            )
            for c in companies
        }

    monkeypatch.setattr(routes, "recommend_for_companies", fake)
    spawned = _capture_spawn(monkeypatch, db)
    cold = routes.recommendations(tickers=",".join(tickers), db=db)
    assert cold["pending"] is True and cold["items"] == {}
    spawned[0]()
    assert len(seen_partial) == 1
    partial = seen_partial[0]
    assert partial["pending"] is True
    assert partial["partial"] is True
    assert partial["computed"] == 10
    assert partial["total"] == 12
    assert set(partial["items"]) == set(tickers[:10])
    done = routes.recommendations(tickers=",".join(tickers), db=db)
    assert done["pending"] is False
    assert set(done["items"]) == set(tickers)


def test_without_tenant_never_cached(db, monkeypatch):
    calls = _fake_engine(monkeypatch)
    db.info.pop("tenant_id", None)
    routes.recommendations(tickers="AAA", db=db)
    routes.recommendations(tickers="AAA", db=db)
    assert len(calls) == 2


def test_concurrent_cold_batch_computes_once_and_never_blocks(db, monkeypatch, tmp_path):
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

    def slow(db_, companies, language=None):
        calls.append(1)
        gate.wait(timeout=5)
        return {
            c.ticker: SimpleNamespace(to_dict=lambda ticker=c.ticker: {"ticker": ticker})
            for c in companies
        }

    monkeypatch.setattr(routes, "recommend_for_companies", slow)
    monkeypatch.setattr(routes, "_batch_session", lambda: Session(engine))
    results = []

    def load():
        with Session(engine) as session:
            session.info["tenant_id"] = tenant
            results.append(routes.recommendations(tickers="AAA,BBB", db=session))

    threads = [threading.Thread(target=load) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    # Ninguna esperó al motor: todas pending al instante, un solo cálculo.
    assert len(results) == 5
    assert all(r["pending"] is True for r in results)
    gate.set()
    with Session(engine) as session:
        session.info["tenant_id"] = tenant
        for _ in range(100):
            done = routes.recommendations(tickers="AAA,BBB", db=session)
            if not done["pending"]:
                break
            threading.Event().wait(0.05)
    assert set(done["items"]) == {"AAA", "BBB"}
    assert len(calls) == 1


class _FakeRedis:
    """Redis mínimo en memoria: get/setex/set(nx,ex)/delete."""

    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def setex(self, key, _ttl, value):
        self.store[key] = value

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    def delete(self, key):
        self.store.pop(key, None)


def test_shared_cache_serves_other_worker_without_recomputing(db, monkeypatch):
    # A23: 2 workers uvicorn, caché en memoria por proceso. El lote que
    # calculó un worker debe servir al otro desde Redis, sin pending.
    fake = _FakeRedis()
    monkeypatch.setattr(routes, "_redis", lambda: fake)
    calls, _spawned = _warm(db, monkeypatch)
    assert len(calls) == 1
    # «Otro worker»: memoria local vacía, solo queda Redis.
    routes._batch_cache.clear()
    spawned = _capture_spawn(monkeypatch, db)
    fresh = routes.recommendations(tickers="AAA,BBB", db=db)
    assert fresh["pending"] is False
    assert fresh["stale"] is False
    assert set(fresh["items"]) == {"AAA", "BBB"}
    assert spawned == []
    assert len(calls) == 1


def test_shared_inflight_marker_avoids_duplicate_compute(db, monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(routes, "_redis", lambda: fake)
    _fake_engine(monkeypatch)
    spawned = _capture_spawn(monkeypatch, db)
    cold = routes.recommendations(tickers="AAA,BBB", db=db)
    assert cold["pending"] is True
    assert len(spawned) == 1
    # Otro worker (memoria vacía, sin inflight local) ve el marcador:
    # pending sin lanzar un segundo cálculo del mismo lote.
    routes._batch_cache.clear()
    routes._batch_inflight.clear()
    again = routes.recommendations(tickers="AAA,BBB", db=db)
    assert again["pending"] is True
    assert len(spawned) == 1
    spawned[0]()


def test_new_ticker_in_universe_salvages_previous_batch_items(db, monkeypatch):
    _warm(db, monkeypatch, tickers="AAA,BBB")
    db.add(Company(
        ticker="CCC", name="CCC", exchange="NYSE", currency="USD",
        company_type="listed", valuation_model="dcf",
    ))
    db.commit()
    calls = _fake_engine(monkeypatch, score=2)
    spawned = _capture_spawn(monkeypatch, db)
    # Universo con una empresa más: no vuelve el frío sin filas; AAA/BBB
    # se sirven fechadas del lote anterior y solo CCC se calcula.
    partial = routes.recommendations(tickers="AAA,BBB,CCC", db=db)
    assert partial["pending"] is True and partial["partial"] is True
    assert set(partial["items"]) == {"AAA", "BBB"}
    assert partial["computed"] == 2 and partial["total"] == 3
    assert len(spawned) == 1
    spawned[0]()
    assert calls == [["CCC"]]
    fresh = routes.recommendations(tickers="AAA,BBB,CCC", db=db)
    assert fresh["pending"] is False and fresh["stale"] is False
    assert set(fresh["items"]) == {"AAA", "BBB", "CCC"}


def test_expired_rescue_is_dated_then_recomputed_even_when_only_one_ticker_is_new(db, monkeypatch):
    clock = [100_000.0]
    monkeypatch.setattr(routes, "time", SimpleNamespace(time=lambda: clock[0], monotonic=lambda: clock[0]))
    fake = _FakeRedis()
    monkeypatch.setattr(routes, "_redis", lambda: fake)
    _warm(db, monkeypatch, tickers="AAA")
    original = routes.recommendations(tickers="AAA", db=db)
    clock[0] += 5 * 3600
    calls = _fake_engine(monkeypatch, score=2)
    spawned = _capture_spawn(monkeypatch, db)
    partial = routes.recommendations(tickers="AAA,BBB", db=db)
    assert partial["stale"] and partial["pending"]
    assert partial["as_of"] == original["as_of"]
    assert partial["items"]["AAA"]["score"] == 1
    spawned[0]()
    assert {ticker for call in calls for ticker in call} == {"AAA", "BBB"}
    fresh = routes.recommendations(tickers="AAA,BBB", db=db)
    assert not fresh["pending"] and not fresh["stale"]
    assert {item["score"] for item in fresh["items"].values()} == {2}


def test_mixed_batch_uses_oldest_row_age_across_redis_and_refreshes_only_expired(db, monkeypatch):
    clock = [100_000.0]
    monkeypatch.setattr(routes, "time", SimpleNamespace(time=lambda: clock[0], monotonic=lambda: clock[0]))
    fake = _FakeRedis()
    monkeypatch.setattr(routes, "_redis", lambda: fake)
    _warm(db, monkeypatch, tickers="AAA")
    original = routes.recommendations(tickers="AAA", db=db)
    clock[0] += 110
    calls = _fake_engine(monkeypatch, score=2)
    spawned = _capture_spawn(monkeypatch, db)
    assert routes.recommendations(tickers="AAA,BBB", db=db)["pending"]
    spawned[0]()
    assert calls == [["BBB"]]
    routes._batch_cache.clear()  # un servidor distinto lee las edades de Redis
    mixed = routes.recommendations(tickers="AAA,BBB", db=db)
    assert not mixed["stale"] and mixed["as_of"] == original["as_of"]
    clock[0] += 10  # AAA exactamente en su TTL; BBB sigue fresca
    stale = routes.recommendations(tickers="AAA,BBB", db=db)
    assert stale["stale"] and stale["as_of"] == original["as_of"]
    assert len(spawned) == 2
    spawned[1]()
    assert calls == [["BBB"], ["AAA"]]
    final = routes.recommendations(tickers="AAA,BBB", db=db)
    assert not final["stale"] and final["as_of"] > original["as_of"]


def test_legacy_batch_without_row_dates_is_not_a_fresh_redis_hit(db, monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(routes, "_redis", lambda: fake)
    _fake_engine(monkeypatch, score=2)
    spawned = _capture_spawn(monkeypatch, db)
    key = (db.get_bind(), db.info["tenant_id"], routes.current_language(), ("AAA",))
    fake.store[routes._shared_key(key)] = '{"computed_at":100000,"items":{"AAA":{"score":1}},"complete":true}'
    cold = routes.recommendations(tickers="AAA", db=db)
    assert cold["items"] == {} and cold["stale"] and cold["pending"]
    spawned[0]()
    assert routes.recommendations(tickers="AAA", db=db)["items"]["AAA"]["score"] == 2
