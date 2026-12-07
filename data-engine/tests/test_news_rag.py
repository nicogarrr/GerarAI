"""Noticias en Qdrant (W-G2): decay/TTL, fecha verificada, ingesta y busqueda.

Sin modelos ni red: store y embedder falsos, BD SQLite en memoria.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, NewsEvent
from app.services.news_rag import (
    build_news_payload,
    date_source_of,
    decay_weight,
    has_verified_date,
    ingest_news_to_rag,
    is_expired,
    news_point_id,
    prune_expired_news,
    search_news,
)
from tests.knowledge_rag_helpers import FakeEmbedder

TODAY = date(2026, 12, 7)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _company(db: Session, ticker: str = "ASTS") -> Company:
    row = Company(
        ticker=ticker,
        name="AST SpaceMobile",
        exchange="NASDAQ",
        currency="USD",
        sector="Space",
        industry="Space",
        company_type="holding",
        valuation_model="pre_revenue",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(row)
    db.commit()
    return row


def _event(
    db: Session,
    company: Company,
    *,
    title: str = "ASTS lanza un satelite",
    summary: str = "La empresa pone en orbita su nuevo satelite.",
    source: str = "yahoo",
    days_ago: int = 2,
    date_source: str | None = "source",
    materiality_score: int = 5,
    impact_direction: str = "neutral",
    requires_update: bool = False,
) -> NewsEvent:
    meta: dict = {}
    if date_source is not None:
        meta["date_source"] = date_source
    row = NewsEvent(
        tenant_id=1,
        company_id=company.id,
        date=datetime.now(UTC) - timedelta(days=days_ago),
        title=title,
        source=source,
        url=f"https://example.com/{title[:8]}",
        summary=summary,
        event_type="general",
        materiality_score=materiality_score,
        impact_direction=impact_direction,
        requires_update=requires_update,
        metadata_=meta,
    )
    db.add(row)
    db.commit()
    return row


def _settings(**over):
    base = SimpleNamespace(
        news_rag_enabled=True,
        news_rag_collection="news_rag_v1",
        news_rag_max_age_days=90,
        news_rag_half_life_days=30.0,
        news_rag_top_k=5,
        knowledge_rag_dense_dims=384,
        knowledge_rag_dense_model="sentence-transformers/all-MiniLM-L6-v2",
        rag_sparse_model="Qdrant/bm25",
        qdrant_url="http://localhost:6333",
    )
    for key, value in over.items():
        setattr(base, key, value)
    return base


class FakeClient:
    def __init__(self):
        self.indexes: list[tuple[str, str]] = []
        self.deleted: list[dict] = []

    def create_payload_index(self, collection, field_name, field_schema):
        self.indexes.append((collection, field_name))

    def delete(self, collection, points_selector, wait=True):
        self.deleted.append({"collection": collection, "selector": points_selector})


class FakeStore:
    def __init__(self, dense_hits=None, sparse_hits=None):
        self.client = FakeClient()
        self.collection = "news_rag_v1"
        self.ensured = 0
        self.upserts: list[dict] = []
        self._dense_hits = dense_hits or []
        self._sparse_hits = sparse_hits or []

    def ensure_collection(self):
        self.ensured += 1

    def upsert(self, ids, dense, sparse, payloads):
        self.upserts.append({"ids": list(ids), "dense": dense, "sparse": sparse, "payloads": payloads})

    def search_dense(self, vector, query_filter, limit):
        return list(self._dense_hits)

    def search_sparse(self, vector, query_filter, limit):
        return list(self._sparse_hits)


@dataclass
class FakePoint:
    id: str
    payload: dict


def _payload(news_id: int, **over):
    base = {
        "news_id": news_id,
        "title": f"Noticia {news_id}",
        "text": f"Texto {news_id}",
        "source": "yahoo",
        "source_uri": f"https://example.com/{news_id}",
        "published_date": "2026-12-05",
        "published_ord": date(2026, 12, 5).toordinal(),
        "date_source": "source",
        "materiality_score": 5,
        "impact_direction": "neutral",
        "event_type": "general",
        "requires_update": False,
        "affected_thesis": False,
    }
    base.update(over)
    return base


# ---------------------------------------------------------------------------
# decay / TTL / ids
# ---------------------------------------------------------------------------


def test_decay_weight_halves_each_half_life():
    assert decay_weight(0, 30.0) == 1.0
    assert decay_weight(30, 30.0) == pytest.approx(0.5)
    assert decay_weight(60, 30.0) == pytest.approx(0.25)
    assert decay_weight(-5, 30.0) == 1.0


def test_decay_weight_rejects_non_positive_half_life():
    with pytest.raises(ValueError):
        decay_weight(10, 0)


def test_is_expired_boundary_is_kept():
    assert is_expired(date(2026, 9, 8), as_of=TODAY, max_age_days=90) is False
    assert is_expired(date(2026, 9, 7), as_of=TODAY, max_age_days=90) is True
    assert is_expired(None, as_of=TODAY, max_age_days=90) is True


def test_news_point_id_is_stable_and_unique():
    assert news_point_id(42) == news_point_id(42)
    assert news_point_id(42) != news_point_id(43)


# ---------------------------------------------------------------------------
# fecha verificada
# ---------------------------------------------------------------------------


def test_date_source_verified_only_for_source_and_gdelt(db):
    company = _company(db)
    assert has_verified_date(_event(db, company, date_source="source")) is True
    assert has_verified_date(_event(db, company, date_source="gdelt_first_seen")) is True
    assert has_verified_date(_event(db, company, date_source="ingested_at_fallback")) is False
    assert has_verified_date(_event(db, company, date_source="unknown")) is False
    assert has_verified_date(_event(db, company, date_source=None)) is False
    assert date_source_of(_event(db, company, date_source=None)) == "unknown"


def test_payload_carries_verified_date_source(db):
    company = _company(db)
    event = _event(db, company, date_source="gdelt_first_seen")
    payload = build_news_payload(event, tenant_id=1, ticker="ASTS")
    assert payload["corpus"] == "news"
    assert payload["date_source"] == "gdelt_first_seen"
    assert payload["published_date"] == event.date.date().isoformat()
    assert payload["news_id"] == event.id
    assert payload["ticker"] == "ASTS"


# ---------------------------------------------------------------------------
# ingesta
# ---------------------------------------------------------------------------


def test_ingest_indexes_verified_and_skips_the_rest(db):
    company = _company(db)
    good = _event(db, company, title="Buena noticia")
    _event(db, company, title="Sin fecha verificada", date_source="ingested_at_fallback")
    _event(db, company, title="De seed", source="seed")
    _event(db, company, title="   ", summary="   ")
    # La caducada (100 dias) ni siquiera llega al bucle: la consulta SQL ya
    # filtra por la ventana de TTL; is_expired solo es defensa en profundidad.
    _event(db, company, title="Caducada", days_ago=100)
    store = FakeStore()
    stats = ingest_news_to_rag(db, settings=_settings(), store=store, embedder=FakeEmbedder(), as_of=TODAY)
    assert stats["status"] == "ok"
    assert stats["indexed"] == 1
    assert stats["skipped"] == {
        "unverified_date": 1,
        "non_feed_source": 1,
        "empty_text": 1,
    }
    assert len(store.upserts) == 1
    assert store.upserts[0]["ids"] == [news_point_id(good.id)]
    assert store.upserts[0]["payloads"][0]["news_id"] == good.id
    assert ("news_rag_v1", "company_id") in store.client.indexes


def test_ingest_is_idempotent_same_point_id(db):
    company = _company(db)
    event = _event(db, company)
    store = FakeStore()
    ingest_news_to_rag(db, settings=_settings(), store=store, embedder=FakeEmbedder(), as_of=TODAY)
    ingest_news_to_rag(db, settings=_settings(), store=store, embedder=FakeEmbedder(), as_of=TODAY)
    assert [u["ids"] for u in store.upserts] == [[news_point_id(event.id)]] * 2


def test_ingest_disabled_touches_nothing(db):
    company = _company(db)
    _event(db, company)
    store = FakeStore()
    stats = ingest_news_to_rag(
        db,
        settings=_settings(news_rag_enabled=False),
        store=store,
        embedder=FakeEmbedder(),
        as_of=TODAY,
    )
    assert stats == {"status": "disabled", "indexed": 0, "skipped": {}}
    assert store.ensured == 0
    assert store.upserts == []


def test_ingest_filters_by_ticker(db):
    asts = _company(db, "ASTS")
    other = _company(db, "TEAM")
    _event(db, asts, title="De ASTS")
    _event(db, other, title="De TEAM")
    store = FakeStore()
    stats = ingest_news_to_rag(
        db,
        settings=_settings(),
        store=store,
        embedder=FakeEmbedder(),
        tickers=["asts"],
        as_of=TODAY,
    )
    assert stats["indexed"] == 1
    assert store.upserts[0]["payloads"][0]["ticker"] == "ASTS"


# ---------------------------------------------------------------------------
# busqueda
# ---------------------------------------------------------------------------


def test_search_applies_decay_and_filters_unverified_and_expired():
    fresh = FakePoint(
        "p-fresh", _payload(1, published_date="2026-12-06", published_ord=date(2026, 12, 6).toordinal())
    )
    old = FakePoint(
        "p-old", _payload(2, published_date="2026-09-10", published_ord=date(2026, 9, 10).toordinal())
    )
    unverified = FakePoint("p-unv", _payload(3, date_source="ingested_at_fallback"))
    store = FakeStore(dense_hits=[fresh, old, unverified], sparse_hits=[old, fresh])
    hits = search_news(
        store,
        FakeEmbedder(),
        tenant_id=1,
        company_id=7,
        query_text="ASTS",
        as_of=TODAY,
        top_k=5,
    )
    # La caducada (88 dias... en realidad 2026-09-10 -> 88 dias, dentro de 90)
    # sigue, pero con menos peso que la fresca; la sin fecha verificada, fuera.
    assert [h.news_id for h in hits] == [1, 2]
    assert hits[0].decay_weight == pytest.approx(0.5 ** (1 / 30.0), abs=1e-3)
    assert hits[0].score > hits[1].score
    assert hits[0].date_source == "source"


def test_search_excludes_points_older_than_ttl():
    expired = FakePoint(
        "p-exp", _payload(9, published_date="2026-08-01", published_ord=date(2026, 8, 1).toordinal())
    )
    store = FakeStore(dense_hits=[expired], sparse_hits=[expired])
    hits = search_news(store, FakeEmbedder(), tenant_id=1, company_id=7, query_text="ASTS", as_of=TODAY)
    assert hits == []


def test_search_empty_returns_empty():
    store = FakeStore()
    assert search_news(store, FakeEmbedder(), tenant_id=1, company_id=7, query_text="ASTS", as_of=TODAY) == []


def test_prune_deletes_points_older_than_ttl():
    store = FakeStore()
    result = prune_expired_news(store, as_of=TODAY, max_age_days=90)
    assert result["status"] == "ok"
    assert result["cutoff_ord"] == date(2026, 9, 8).toordinal()
    assert len(store.client.deleted) == 1
    assert store.client.deleted[0]["collection"] == "news_rag_v1"
