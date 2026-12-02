"""Marca ``metadata.public`` de las noticias (#6242): solo tests.

El analisis manual es contenido del usuario (``public: False``) y nunca debe
servirse como fallback compartido; la ingesta de fuentes publicas es
compartible (``public: True``).
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, NewsEvent, Tenant
from app.schemas.api import NewsFeedItem
from app.services.news_service import NewsService


def _db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.flush()
    return engine, db


def test_manual_analysis_is_persisted_as_private():
    engine, db = _db()
    NewsService().analyze_manual_news(db, "Nota privada del usuario sobre una empresa", "manual", None)
    db.commit()
    event = db.query(NewsEvent).one()
    assert event.metadata_["public"] is False
    db.close()
    engine.dispose()


def test_manual_analysis_stays_private_whatever_the_source_label():
    engine, db = _db()
    NewsService().analyze_manual_news(
        db, "Titular pegado a mano", "rss", "https://publisher.example/pegado"
    )
    db.commit()
    assert db.query(NewsEvent).one().metadata_["public"] is False
    db.close()
    engine.dispose()


def test_public_feed_ingestion_is_persisted_as_public():
    engine, db = _db()
    NewsService().ingest_news_items(
        db,
        [NewsFeedItem(title="Company files 8-K with the SEC", url="https://www.sec.gov/Archives/edgar/data/1/x.htm")],
        default_source="rss",
        connector="rss",
    )
    db.commit()
    assert db.query(NewsEvent).one().metadata_["public"] is True
    db.close()
    engine.dispose()
