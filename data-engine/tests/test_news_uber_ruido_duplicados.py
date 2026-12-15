"""Ficha UBER (281 filas, auditoría 2026-12-15): ruido y duplicados.

- Notas de analistas del mismo día se agrupan en una fila con recuento y
  cobertura visible (no se borra ninguna fuente).
- Explicativos del movimiento y roundups genéricos que no citan a la
  empresa en el titular salen del flujo de la ficha.
- El hecho real sigue, y el orden servido es cronológico estricto.
"""

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import news as news_module
from app.core.database import get_db
from app.models.entities import Base, Company, NewsEvent, Tenant
from app.services.ticker_news_lane import (
    is_analyst_action_headline,
    is_stock_move_explainer,
)

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def _event(company_id, title, url, *, minutes=0, summary=None):
    return NewsEvent(
        tenant_id=1,
        company_id=company_id,
        title=title,
        summary=summary,
        source="rss",
        url=url,
        date=NOW - timedelta(minutes=minutes),
        metadata_={"connector": "rss", "date_source": "source"},
    )


def _client(events):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    db = factory()
    db.add(Tenant(id=1, external_id="t"))
    uber = Company(
        ticker="UBER",
        name="Uber Technologies Inc",
        exchange="NYSE",
        currency="USD",
        company_type="holding",
        valuation_model="unassigned",
    )
    db.add(uber)
    db.flush()
    for event in events(uber.id):
        db.add(event)
    db.commit()

    app = FastAPI()
    app.include_router(news_module.router, prefix="/api/news")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_generos_uber():
    assert is_analyst_action_headline("BofA raises Uber price target to $110")
    assert is_analyst_action_headline("Goldman Sachs maintains Buy rating on Uber")
    # Con el hecho dentro no es boilerplate: es la noticia de resultados.
    assert not is_analyst_action_headline(
        "Uber beats revenue expectations; BofA raises price target"
    )
    assert is_stock_move_explainer("Why Uber stock is rising today")
    assert is_stock_move_explainer("Uber earnings preview: what to expect")
    assert not is_stock_move_explainer("Uber launches robotaxi service in London")


def test_ficha_uber_agrupa_analistas_y_filtra_ruido():
    def events(cid):
        return [
            _event(cid, "Uber beats revenue expectations and raises guidance",
                   "https://x.example/real", minutes=10),
            _event(cid, "BofA raises Uber price target to $110",
                   "https://x.example/pt1", minutes=20),
            _event(cid, "Goldman Sachs maintains Buy rating on Uber",
                   "https://x.example/pt2", minutes=30),
            _event(cid, "Morgan Stanley cuts Uber price target to $95",
                   "https://x.example/pt3", minutes=40),
            _event(cid, "Why Uber stock is rising today",
                   "https://x.example/why", minutes=50),
            _event(cid, "Uber earnings preview: what to expect",
                   "https://x.example/preview", minutes=60),
            _event(
                cid, "Stock market today: indexes close higher",
                "https://x.example/roundup", minutes=70,
                summary="Uber rose. Uber led ride-hailing. Uber volume jumped.",
            ),
            _event(cid, "Uber launches robotaxi service in London",
                   "https://x.example/robotaxi", minutes=80),
        ]

    body = _client(events).get("/api/news?ticker=UBER").json()
    titles = [row["title"] for row in body]
    # Ruido fuera; hecho real y lanzamiento dentro.
    assert not any("Why Uber stock" in t for t in titles)
    assert not any("earnings preview" in t for t in titles)
    assert not any("Stock market today" in t for t in titles)
    assert any("beats revenue" in t for t in titles)
    assert any("robotaxi" in t for t in titles)
    # Tres notas de analistas = una fila agrupada con cobertura completa.
    analyst = [row for row in body if row.get("cluster_count")]
    assert len(analyst) == 1
    assert analyst[0]["cluster_count"] == 3
    assert "3 notas de analistas sobre UBER" in analyst[0]["title"]
    assert analyst[0]["coverage_count"] == 3
    assert len(analyst[0]["coverage"]) == 2
    # Cronológico estricto: las fechas servidas solo bajan.
    dates = [row["date"] for row in body]
    assert dates == sorted(dates, reverse=True)
    assert len(body) == 3
