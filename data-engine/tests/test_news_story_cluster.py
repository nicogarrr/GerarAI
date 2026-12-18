"""Portada /api/news: agrupación de la misma historia entre medios."""

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import news as news_module
from app.core.database import get_db
from app.models.entities import Base, Company, NewsEvent, Tenant
from app.services.news_headline_translation import fingerprint

NOW = datetime(2026, 10, 18, 12, tzinfo=UTC)


def _company(ticker: str, name: str) -> Company:
    return Company(
        ticker=ticker,
        name=name,
        exchange="NASDAQ",
        currency="USD",
        company_type="holding",
        valuation_model="unassigned",
    )


def _event(company_id, title, url, source="rss", **kw):
    return NewsEvent(
        tenant_id=1,
        company_id=company_id,
        title=title,
        source=source,
        url=url,
        date=kw.pop("date", NOW),
        metadata_=kw.pop("metadata_", {"connector": "rss", "date_source": "source"}),
        **kw,
    )


def _client(events_by_company):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    db = factory()
    db.add(Tenant(id=1, external_id="t"))
    companies = {}
    for ticker, name, events in events_by_company:
        company = _company(ticker, name)
        db.add(company)
        db.flush()
        companies[ticker] = company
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


def test_misma_historia_reescrita_se_agrupa_con_cobertura():
    """JPMorgan Coin en dos medios con titulares reescritos -> una sola fila."""
    events = [
        ("JPM", "JPMorgan Chase & Co", [
            _event(None, "JPMorgan brings deposit token JPM Coin to Ethereum for institutional clients",
                   "https://tradingview.example/1", source="TradingView",
                   date=NOW - timedelta(hours=3)),
            _event(None, "JPMorgan Expands Institutional Deposit Token JPM Coin to Ethereum Network",
                   "https://bloomingbit.example/1", source="bloomingbit", date=NOW),
        ]),
    ]
    body = _client(events).get("/api/news").json()
    assert len(body) == 1
    row = body[0]
    # Representante: la más reciente (bloomingbit, fecha NOW).
    assert row["title"] == "JPMorgan Expands Institutional Deposit Token JPM Coin to Ethereum Network"
    assert row["coverage_count"] == 2
    assert row["coverage"] == [
        {
            "source": "TradingView",
            "url": "https://tradingview.example/1",
            "title": "JPMorgan brings deposit token JPM Coin to Ethereum for institutional clients",
            # Atribución de la copia absorbida, declarada en cobertura.
            "ticker": "JPM",
        }
    ]


def test_historias_distintas_de_la_misma_empresa_no_se_agrupan():
    events = [
        ("META", "Meta Platforms Inc", [
            _event(None, "Meta Faces Fresh Privacy Scrutiny Over AI Smart Glasses",
                   "https://a.example/1", date=NOW),
            _event(None, "Meta announces new data center in Louisiana",
                   "https://a.example/2", date=NOW - timedelta(hours=2)),
        ]),
    ]
    body = _client(events).get("/api/news").json()
    assert len(body) == 2
    assert all(row["coverage_count"] is None for row in body)


def test_cross_idioma_se_agrupa_con_traduccion_cacheada():
    """Titular EN con traducción ES cacheada se agrupa con la versión ES."""
    en_title = "SpaceX Gets a Buy rating from Bernstein"
    metadata_en = {
        "connector": "rss",
        "date_source": "source",
        "headline_translation": {
            "status": "translated",
            "text": "SpaceX recibe una recomendación de compra de Bernstein",
            "fingerprint": fingerprint(en_title),
        },
    }
    events = [
        ("SPCX", "Space Exploration Technologies", [
            _event(None, "SpaceX recibe recomendación de compra de Bernstein",
                   "https://ms.example/es", source="MarketScreener",
                   date=NOW - timedelta(hours=1)),
            _event(None, en_title, "https://ms.example/en", source="MarketScreener EN",
                   date=NOW, metadata_=metadata_en),
        ]),
    ]
    body = _client(events).get("/api/news").json()
    assert len(body) == 1
    assert body[0]["coverage_count"] == 2


def test_titular_literal_corto_sigue_dedupeado():
    """Titulares de dos palabras idénticos: dedupe literal aunque la firma sea corta."""
    events = [
        ("ACME", "Acme Corp", [
            _event(None, "Acme beats", "https://pub.example/1", date=NOW - timedelta(hours=1)),
            _event(None, "Acme beats", "https://pub.example/2", date=NOW),
        ]),
    ]
    body = _client(events).get("/api/news").json()
    assert len(body) == 1
    assert body[0]["coverage_count"] == 2


def test_ventana_48h_no_agrupa_reescrituras_separadas_en_el_tiempo():
    """Misma historia reescrita fuera de la ventana de 48 h: no se agrupa."""
    events = [
        ("ACME", "Acme Corp", [
            _event(None, "Acme launches fusion reactor prototype in Nevada desert",
                   "https://pub.example/1", date=NOW - timedelta(days=6)),
            _event(None, "Acme unveils fusion reactor prototype at Nevada site",
                   "https://pub.example/2", date=NOW),
        ]),
    ]
    body = _client(events).get("/api/news").json()
    assert len(body) == 2


def test_ficha_empresa_agrupa_misma_historia():
    """En la ficha (?ticker=) la misma historia se agrupa como en portada
    (auditoría 2026-12-14: NVDA repetía titulares sin agrupar)."""
    events = [
        ("JPM", "JPMorgan Chase & Co", [
            _event(None, "JPMorgan brings deposit token JPM Coin to Ethereum for institutional clients",
                   "https://tradingview.example/1", source="TradingView",
                   date=NOW - timedelta(hours=3)),
            _event(None, "JPMorgan Expands Institutional Deposit Token JPM Coin to Ethereum Network",
                   "https://bloomingbit.example/1", source="bloomingbit", date=NOW),
        ]),
    ]
    body = _client(events).get("/api/news?ticker=JPM").json()
    assert len(body) == 1
    assert body[0]["coverage_count"] == 2


def test_ficha_editorial_keeps_primary_and_attributed_media_not_aggregators_or_unknown():
    events = [("JPM", "JPMorgan Chase & Co", [
        _event(None, "JPMorgan releases fourth-quarter results", "https://www.sec.gov/Archives/report", source="SEC"),
        _event(None, "JPMorgan plans to hire in Asia", "https://www.reuters.com/story/hiring", source="Reuters"),
        _event(None, "JPMorgan expands lending presence in Europe", "https://tradingview.com/news/post", source="TradingView"),
        _event(None, "JPMorgan launches savings product", "https://shattered.io/finance/jpm", source="shattered.io"),
        _event(None, "JPMorgan private note", None, source="manual", metadata_={"public": False}),
    ])]
    client = _client(events)
    filtered = client.get("/api/news?ticker=JPM&editorial_only=true").json()
    assert {row["source"] for row in filtered} == {"SEC", "Reuters", "manual"}
    assert any(row["source"] == "TradingView" for row in client.get("/api/news?ticker=JPM").json())


def _client_untagged(events):
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    db = factory()
    db.add(Tenant(id=1, external_id="t"))
    for event in events:
        db.add(event)
    db.commit()

    app = FastAPI()
    app.include_router(news_module.router, prefix="/api/news")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_misma_nota_con_y_sin_traduccion_cacheada_se_agrupa():
    """Caso Mariachi (prod 19-oct-2026): dos copias del mismo titular EN; una
    con traducción ES cacheada y otra sin ella. Antes no se agrupaban porque
    la firma solo miraba el idioma cacheado; ahora la firma es bilingüe."""
    title = "Mariachi Singer Aaron Nicholas Reimagine Islands in the Stream as a Vibrant Anthem"
    # Carril macro: tras #1785 el wire sin empresa solo entra en «Todas» si es
    # macro; el test fija el agrupado, no la visibilidad de portada.
    metadata_con_traduccion = {
        "connector": "rss",
        "date_source": "source",
        "news_lane": "macro",
        "headline_translation": {
            "status": "translated",
            "text": "El cantante de mariachi Aaron Nicholas reimagina Islands in the Stream como un vibrante himno",
            "fingerprint": fingerprint(title),
        },
    }
    events = [
        _event(None, title, "https://prn.example/1", source="PR Newswire",
               date=NOW - timedelta(minutes=5),
               metadata_={"connector": "rss", "date_source": "source", "news_lane": "macro"}),
        _event(None, title, "https://prn.example/2", source="PR Newswire",
               date=NOW, metadata_=metadata_con_traduccion),
    ]
    body = _client_untagged(events).get("/api/news").json()
    assert len(body) == 1
    assert body[0]["coverage_count"] == 2


def test_historias_distintas_sin_empresa_no_se_agrupan_con_firma_bilingue():
    """Control: dos notas de agencia distintas y sin empresa no se juntan."""
    events = [
        _event(None, "Mariachi Singer Aaron Nicholas Reimagine Islands in the Stream",
               "https://prn.example/10", source="PR Newswire", date=NOW,
               metadata_={"connector": "rss", "date_source": "source", "news_lane": "macro"}),
        _event(None, "World Food Championships Crown 10 Category Champions at WFC2026",
               "https://prn.example/11", source="PR Newswire", date=NOW,
               metadata_={"connector": "rss", "date_source": "source", "news_lane": "macro"}),
    ]
    body = _client_untagged(events).get("/api/news").json()
    assert len(body) == 2


def test_misma_historia_bn_y_bn_to_se_agrupa():
    """BN y BN.TO son la misma empresa: una historia, una fila."""
    events = [
        ("BN", "Brookfield Corporation", [
            _event(None, "Brookfield Corporation raises quarterly dividend to shareholders",
                   "https://a.example/1", source="Reuters", date=NOW),
        ]),
        ("BN.TO", "Brookfield Corporation", [
            _event(None, "Brookfield raises quarterly dividend for shareholders",
                   "https://b.example/2", source="MarketWatch",
                   date=NOW - timedelta(minutes=30)),
        ]),
    ]
    body = _client(events).get("/api/news").json()
    assert len(body) == 1
    assert body[0]["coverage_count"] == 2


def test_orden_cronologico_no_por_materialidad():
    """14, 29, 37, 51, 39 min ya no: el flujo baja en el tiempo."""
    def at(minutes):
        return NOW - timedelta(minutes=minutes)
    events = [
        ("BN", "Brookfield Corporation", [
            _event(None, "Brookfield announces infrastructure fund closing",
                   "https://a.example/51", date=at(51), materiality_score=10),
            _event(None, "Brookfield sells office tower in Toronto",
                   "https://a.example/39", date=at(39), materiality_score=1),
            _event(None, "Brookfield appoints new chief financial officer",
                   "https://a.example/14", date=at(14), materiality_score=1),
        ]),
        ("UNH", "UnitedHealth Group", [
            _event(None, "UnitedHealth expands Medicare Advantage footprint",
                   "https://a.example/29", date=at(29), materiality_score=9),
            _event(None, "UnitedHealth opens new clinic in Ohio",
                   "https://a.example/37", date=at(37), materiality_score=1),
        ]),
    ]
    body = _client(events).get("/api/news").json()
    dates = [row["date"] for row in body]
    assert dates == sorted(dates, reverse=True)
    assert [row["url"] for row in body] == [
        "https://a.example/14", "https://a.example/29", "https://a.example/37",
        "https://a.example/39", "https://a.example/51",
    ]


def test_puente_entre_grupos_visibles_una_sola_fila_y_pagina_llena():
    """La copia puente (URL de la primera historia, titular de la segunda)
    funde ambos grupos ya visibles: una fila con cobertura 3 y la página
    se rellena con la siguiente historia distinta, sin contar el grupo
    fundido en el offset."""
    events = [
        ("ACME", "Acme Corp", [
            _event(None, "Acme wins satellite contract rural broadband network",
                   "https://a.example/1", date=NOW),
            _event(None, "Acme quarterly outlook raised strong demand regions",
                   "https://b.example/2", date=NOW - timedelta(hours=1)),
            _event(None, "Acme quarterly outlook raised strong demand regions",
                   "https://www.a.example/1?utm_source=feed",
                   date=NOW - timedelta(hours=2)),
            _event(None, "Acme board approves share repurchase program investors",
                   "https://d.example/4", date=NOW - timedelta(hours=3)),
        ]),
    ]
    client = _client(events)
    body = client.get("/api/news?limit=2").json()
    assert [row["url"] for row in body] == [
        "https://a.example/1", "https://d.example/4",
    ]
    assert body[0]["coverage_count"] == 3
    assert {entry["url"] for entry in body[0]["coverage"]} == {
        "https://b.example/2",
        "https://www.a.example/1?utm_source=feed",
    }
    page2 = client.get("/api/news?limit=1&offset=1").json()
    assert [row["url"] for row in page2] == ["https://d.example/4"]
