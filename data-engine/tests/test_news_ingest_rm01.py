"""RM-01 (auditoria maestra 2026-12-15): la importacion masiva de
noticias por la API no publica entre tenants salvo para el propietario.

Antes cualquier cuenta podia inyectar hasta 100 items con fuente libre
(«manual_feed», incluso «SEC») y se persistian ``public: True``, visibles
para otros workspaces. Ahora: no propietario -> privado, fuente forzada
a «manual» y tanda acotada; propietario -> ingesta publica como antes.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import news as news_routes
from app.models.entities import Base, NewsEvent, Tenant
from app.schemas.api import NewsFeedItem, NewsIngestRequest


def _db(external_id: str, user_id: str):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id=external_id))
    db.commit()
    db.info["tenant_id"] = 1
    db.info["user_id"] = user_id
    return engine, db


def _payload(source: str = "SEC", items: int = 1) -> NewsIngestRequest:
    return NewsIngestRequest(
        source=source,
        items=[
            NewsFeedItem(
                title=f"Empresa anuncia resultados trimestrales {i}",
                text="La empresa anuncia resultados trimestrales.",
                url=f"https://example.com/noticia-{i}",
                source=source,
            )
            for i in range(items)
        ],
    )


def test_non_owner_ingest_is_private_and_source_forced_manual(monkeypatch):
    monkeypatch.setattr(
        news_routes, "get_settings",
        lambda: SimpleNamespace(global_alert_owner_user_id="owner-1"),
    )
    engine, db = _db(external_id="user-2", user_id="user-2")
    news_routes.ingest_news(_payload(source="SEC"), db=db)
    db.commit()
    event = db.query(NewsEvent).one()
    assert event.metadata_["public"] is False
    assert event.source == "manual"
    db.close()
    engine.dispose()


def test_non_owner_ingest_batch_is_capped(monkeypatch):
    monkeypatch.setattr(
        news_routes, "get_settings",
        lambda: SimpleNamespace(global_alert_owner_user_id="owner-1"),
    )
    engine, db = _db(external_id="user-2", user_id="user-2")
    with pytest.raises(HTTPException) as exc:
        news_routes.ingest_news(_payload(items=21), db=db)
    assert exc.value.status_code == 422
    assert db.query(NewsEvent).count() == 0
    db.close()
    engine.dispose()


def test_owner_ingest_stays_public(monkeypatch):
    monkeypatch.setattr(
        news_routes, "get_settings",
        lambda: SimpleNamespace(global_alert_owner_user_id="owner-1"),
    )
    engine, db = _db(external_id="owner-1", user_id="owner-1")
    news_routes.ingest_news(_payload(source="rss"), db=db)
    db.commit()
    event = db.query(NewsEvent).one()
    assert event.metadata_["public"] is True
    assert event.source == "rss"
    db.close()
    engine.dispose()


def test_same_user_id_in_other_tenant_is_not_owner(monkeypatch):
    monkeypatch.setattr(
        news_routes, "get_settings",
        lambda: SimpleNamespace(global_alert_owner_user_id="owner-1"),
    )
    engine, db = _db(external_id="otro-tenant", user_id="owner-1")
    news_routes.ingest_news(_payload(source="rss"), db=db)
    db.commit()
    assert db.query(NewsEvent).one().metadata_["public"] is False
    db.close()
    engine.dispose()
