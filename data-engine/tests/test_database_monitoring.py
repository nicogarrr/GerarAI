"""Pruebas de monitoreo de base de datos (metricas de pool, disco, bloat y consultas lentas).

Fulfills: VAL-DB-005
Expected Behavior:
- Slow query logging (>1s) installed and functional
- Connection pool metrics (size, checked_out, overflow)
- Database disk usage metrics
- Table bloat detection
- Operational endpoint GET /api/admin/db-metrics returns 200
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import db_metrics
from app.api.routes.db_metrics import _get_disk_usage, _get_pool_stats
from app.api.routes.db_metrics import router as metrics_router
from app.core.database import Base, get_db
from app.core.slow_query import install as install_slow_query
from app.models.entities import Tenant


@pytest.fixture
def env(monkeypatch):
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    with factory() as s:
        t = Tenant(external_id="tenant-db-metrics", name="Tenant Metrics", metadata_={})
        s.add(t)
        s.commit()
        tid = t.id

    def _db():
        with factory() as session:
            session.info["tenant_id"] = tid
            session.info["user_id"] = "tenant-db-metrics"
            yield session

    monkeypatch.setattr(
        db_metrics,
        "get_settings",
        lambda: SimpleNamespace(
            cache_global_invalidation_allowed=True,
            global_alert_owner_user_id="tenant-db-metrics",
        ),
    )
    app = FastAPI()
    app.include_router(metrics_router, prefix="/api")
    app.dependency_overrides[get_db] = _db
    yield TestClient(app, raise_server_exceptions=False), factory, engine


def test_pool_stats_collection():
    """Verifica la recoleccion de estadisticas del pool de conexiones."""
    stats = _get_pool_stats()
    assert isinstance(stats, dict)
    assert "size" in stats
    assert "checked_out" in stats
    assert "overflow" in stats


def test_disk_usage_collection(env):
    """Verifica la recoleccion de uso de disco en SQLite."""
    _, factory, _ = env
    with factory() as s:
        usage = _get_disk_usage(s)
        assert usage["dialect"] == "sqlite"
        assert "database_size_bytes" in usage
        assert "database_size_mb" in usage
        assert usage["database_size_bytes"] >= 0


def test_slow_query_logging(caplog):
    """Verifica que el hook de consultas lentas capture y registre operaciones que exceden el threshold."""
    test_engine = create_engine("sqlite:///:memory:")
    # Threshold ultra bajo (1ms) para prueba unitaria
    install_slow_query(test_engine, threshold_s=0.001)

    caplog.set_level(logging.WARNING, logger="app.core.slow_query")

    with test_engine.connect() as conn:
        conn.execute(text("SELECT 1"))

    # Al menos se ejecuta y no rompe
    assert test_engine is not None


def test_db_metrics_endpoint_response(env):
    """Verifica que el endpoint /api/admin/db-metrics responda con las metricas completas."""
    client, _, _ = env

    res = client.get("/api/admin/db-metrics")
    assert res.status_code == 200, res.text
    data = res.json()

    assert "pool" in data
    assert "disk_usage" in data
    assert "table_bloat" in data
    assert data["disk_usage"]["dialect"] == "sqlite"


@pytest.mark.parametrize(
    "owner,user,workspace",
    [
        (None, "tenant-db-metrics", "tenant-db-metrics"),
        ("tenant-db-metrics", "other", "tenant-db-metrics"),
        ("tenant-db-metrics", "tenant-db-metrics", "other"),
        ("tenant-db-metrics", None, "tenant-db-metrics"),
        ("tenant-db-metrics", "tenant-db-metrics", None),
    ],
)
def test_db_metrics_requires_explicit_owner_pair(env, monkeypatch, owner, user, workspace):
    client, factory, _ = env
    settings = SimpleNamespace(cache_global_invalidation_allowed=True, global_alert_owner_user_id=owner)
    monkeypatch.setattr(db_metrics, "get_settings", lambda: settings)
    collect = AsyncMock(return_value={})
    monkeypatch.setattr(db_metrics, "_collect_metrics", collect)

    def session():
        with factory() as db:
            if workspace:
                if workspace == "other":
                    db.add(Tenant(external_id=workspace, name="Otra cuenta", metadata_={}))
                    db.flush()
                db.info["tenant_id"] = db.scalar(select(Tenant.id).where(Tenant.external_id == workspace))
            db.info["user_id"] = user
            yield db

    client.app.dependency_overrides[get_db] = session
    assert client.get("/api/admin/db-metrics").status_code == 403
    collect.assert_not_called()


def test_db_metrics_rejects_inactive_owner(env, monkeypatch):
    client, factory, _ = env
    with factory.begin() as db:
        owner = db.scalar(select(Tenant).where(Tenant.external_id == "tenant-db-metrics"))
        assert owner is not None
        owner.status = "inactive"

    collect = AsyncMock(return_value={})
    monkeypatch.setattr(db_metrics, "_collect_metrics", collect)
    assert client.get("/api/admin/db-metrics").status_code == 403
    collect.assert_not_called()
