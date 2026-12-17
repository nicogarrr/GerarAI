"""Ficha por ticker: dedupe canónico, relevancia y orden (auditoría 2026-12-17).

Tres síntomas en la ficha de BRK.B: la misma historia repetida con el
titular reescrito, ruido tangencial de la franquicia Berkshire Hathaway
HomeServices y un orden que no era cronológico estricto. El criterio es
único y general (sin parches por ticker): identidad por URL canónica,
marca filial sin señal material fuera, fecha descendente con id de
desempate.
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
from app.services.news_relevance import (
    company_is_relevant,
    headline_subsidiary_brand_only,
)
from app.services.news_story_cluster import canonical_url_key

NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)
BRK = ("BRK.B", "Berkshire Hathaway Inc.")


def _event(title, url, *, date=NOW, source="Reuters", summary=None, metadata=None):
    return NewsEvent(
        tenant_id=1,
        company_id=None,
        title=title,
        summary=summary,
        source=source,
        url=url,
        date=date,
        metadata_=metadata or {"connector": "rss", "date_source": "source"},
    )


def _client(events):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    company = Company(
        ticker=BRK[0], name=BRK[1], exchange="NYSE", currency="USD",
        company_type="holding", valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    for event in events:
        event.company_id = company.id
        db.add(event)
    db.commit()
    app = FastAPI()
    app.include_router(news_module.router, prefix="/api/news")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_marca_filial_tangencial_no_es_relevante():
    for headline in (
        "Berkshire Hathaway HomeServices Florida Properties welcomes new agent",
        "Luxury home listed by Berkshire Hathaway HomeServices in Austin",
        "Berkshire Hathaway GUARD Insurance opens local office",
        "Berkshire Hathaway Energy sponsors community fun run",
    ):
        assert headline_subsidiary_brand_only(*BRK, headline), headline
        assert not company_is_relevant(
            *BRK, headline=headline, summary=f"{headline}. {headline}.",
        ), headline


def test_hecho_material_de_la_filial_si_entra():
    for headline in (
        "Berkshire Hathaway Energy to acquire utility in $2B deal",
        "Berkshire Hathaway HomeServices parent reports earnings beat",
        "Berkshire Hathaway reports quarterly earnings, operating profit rises",
        "Berkshire Hathaway annual meeting draws thousands to Omaha",
        "Warren Buffett steps down as Berkshire Hathaway CEO",
    ):
        assert not headline_subsidiary_brand_only(*BRK, headline), headline
        assert company_is_relevant(*BRK, headline=headline, summary=""), headline


def test_marca_filial_es_general_no_parche_por_ticker():
    assert headline_subsidiary_brand_only(
        "SAN", "Banco Santander",
        "Santander Consumer Finance launches new auto loan",
    )
    assert not headline_subsidiary_brand_only(
        "SAN", "Banco Santander",
        "Santander Consumer Finance profit rises on lending growth",
    )
    assert headline_subsidiary_brand_only(
        "BN", "Brookfield Corporation",
        "Brookfield Asset Management opens Toronto office",
    )
    assert not headline_subsidiary_brand_only(
        "BN", "Brookfield Corporation",
        "Brookfield Asset Management closes $5B fund",
    )


def test_url_canonica_ignora_seguimiento_y_amp():
    assert canonical_url_key(
        "https://www.example.com/noticia/123/?utm_source=x&fbclid=y"
    ) == "example.com/noticia/123"
    assert canonical_url_key(
        "http://example.com/noticia/123/amp"
    ) == "example.com/noticia/123"
    # Un parámetro con significado sí distingue artículos.
    assert canonical_url_key(
        "https://example.com/noticia?id=1"
    ) != canonical_url_key("https://example.com/noticia?id=2")
    # La raíz no identifica ningún artículo.
    assert canonical_url_key("https://example.com/") == ""
    assert canonical_url_key(None) == ""


def test_ficha_agrupa_misma_url_con_titular_reescrito():
    events = [
        _event(
            "Berkshire Hathaway raises cash pile to record level",
            "https://www.example.com/berkshire-cash?utm_source=feed",
            date=NOW,
        ),
        _event(
            "La caja de Berkshire alcanza un máximo histórico",
            "https://example.com/berkshire-cash/",
            date=NOW - timedelta(hours=2), source="EFE",
        ),
        _event(
            "Berkshire Hathaway buys back shares worth $1 billion",
            "https://example.com/berkshire-buyback",
            date=NOW - timedelta(hours=1),
        ),
    ]
    rows = _client(events).get(
        "/api/news", params={"ticker": "BRK.B", "limit": 10},
    ).json()
    assert [row["url"] for row in rows] == [
        "https://www.example.com/berkshire-cash?utm_source=feed",
        "https://example.com/berkshire-buyback",
    ]
    assert rows[0]["coverage_count"] == 2


def test_ficha_filtra_franquicia_y_ordena_cronologico_estricto():
    events = [
        _event(
            "Berkshire Hathaway HomeServices Florida Properties welcomes agent",
            "https://example.com/bhhs-local", date=NOW,
        ),
        _event(
            "Berkshire Hathaway operating earnings climb on insurance strength",
            "https://example.com/brk-earnings", date=NOW - timedelta(minutes=51),
        ),
        _event(
            "Berkshire Hathaway buys stake in insurer Chubb",
            "https://example.com/brk-chubb", date=NOW - timedelta(minutes=14),
        ),
        _event(
            "Berkshire Hathaway cash position reaches new record",
            "https://example.com/brk-cash", date=NOW - timedelta(minutes=39),
        ),
    ]
    rows = _client(events).get(
        "/api/news", params={"ticker": "BRK.B", "limit": 10},
    ).json()
    assert [row["url"] for row in rows] == [
        "https://example.com/brk-chubb",
        "https://example.com/brk-cash",
        "https://example.com/brk-earnings",
    ]
    dates = [row["date"] for row in rows]
    assert dates == sorted(dates, reverse=True)
