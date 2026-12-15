"""Proyección abierta cacheada: singleflight + huella de pertenencia.

Producción 2026-12-15: ~38.000 alertas visibles triadas en Python en cada
carga de la bandeja prioritaria (11 s en vacío, 105 s bajo contención); la
campana ya cacheaba su conteo, pero no compartía el cálculo con la bandeja.
La copia en memoria solo se sirve si la huella (count/max/sum de id del
mismo statement) no ha cambiado: cualquier alta/ack/snooze fuerza recálculo
en la siguiente lectura, y las lecturas concurrentes comparten un cálculo.
"""
from __future__ import annotations

import threading
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import alerts as routes
from app.api.routes.alerts import alert_inbox
from app.models.entities import Base, ResearchAlert


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        # Tenant único por test: las cachés en proceso son del módulo.
        session.info["tenant_id"] = f"tenant-cache-{uuid4().hex[:8]}"
        yield session


def _alert(db, key, *, severity="medium", status="open"):
    db.add(ResearchAlert(
        company_id=None, alert_type="price_above", severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-cache-{key}-{uuid4().hex[:6]}",
        channels=["in_app"], status=status,
        last_triggered_at=datetime.now(UTC),
        metadata_={"source_url": f"https://example.com/{key}"},
    ))


def _counting(monkeypatch):
    calls = []
    original = routes._compute_alert_projection

    def counting(db_, statement, now):
        calls.append(1)
        return original(db_, statement, now)

    monkeypatch.setattr(routes, "_compute_alert_projection", counting)
    return calls


def test_second_load_serves_cache_without_retriaging(db, monkeypatch):
    for i in range(5):
        _alert(db, f"hit-{i}", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    first = alert_inbox(db=db)
    second = alert_inbox(db=db)
    assert first.open_count == second.open_count
    assert first.open_count.open == 5
    assert len(second.items) == 5
    assert len(calls) == 1


def test_membership_change_invalidates_via_fingerprint(db):
    _alert(db, "uno")
    _alert(db, "dos")
    db.commit()
    assert alert_inbox(db=db).open_count.open == 2
    # Ack directo en BD (sin pasar por la ruta): la huella lo ve igual.
    row = db.query(ResearchAlert).filter(
        ResearchAlert.title.like("Alerta uno%")).one()
    row.status = "acknowledged"
    db.commit()
    assert alert_inbox(db=db).open_count.open == 1
    _alert(db, "tres")
    db.commit()
    assert alert_inbox(db=db).open_count.open == 2


def test_concurrent_cold_loads_compute_once(monkeypatch, tmp_path):
    # Una sola BD compartida entre hilos (SQLite en memoria es por conexión).
    engine = create_engine(
        f"sqlite:///{tmp_path}/alerts-cache.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    tenant = f"tenant-cache-{uuid4().hex[:8]}"
    db = Session(engine)
    db.info["tenant_id"] = tenant
    for i in range(3):
        _alert(db, f"cold-{i}", severity="high")
    db.commit()
    calls = []
    original = routes._compute_alert_projection
    gate = threading.Event()

    def slow(db_, statement, now):
        calls.append(1)
        gate.wait(timeout=5)
        return original(db_, statement, now)

    monkeypatch.setattr(routes, "_compute_alert_projection", slow)
    results = []

    def load():
        with Session(engine) as session:
            session.info["tenant_id"] = tenant
            results.append(alert_inbox(db=session).open_count.open)

    threads = [threading.Thread(target=load) for _ in range(6)]
    for thread in threads:
        thread.start()
    # Dar tiempo a que las seis cargas lleguen a la proyección en frío.
    threading.Event().wait(0.5)
    gate.set()
    for thread in threads:
        thread.join(timeout=10)
    assert results == [3] * 6
    assert len(calls) == 1


def test_other_tenant_never_reads_cached_projection(db, monkeypatch):
    _alert(db, "propia")
    db.commit()
    calls = _counting(monkeypatch)
    assert alert_inbox(db=db).open_count.open == 1
    # Otro tenant sobre el mismo bind: otra clave, recalcula con su scope;
    # nunca hereda la copia del primero.
    db.info["tenant_id"] = f"tenant-otro-{uuid4().hex[:8]}"
    alert_inbox(db=db)
    assert len(calls) == 2
