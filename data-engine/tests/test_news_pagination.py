"""Paginacion y filtro de carril de /api/news (scroll infinito)."""

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import news as news_module
from app.core.database import get_db
from app.models.entities import Base, Company, NewsEvent, Tenant

# Relativa a ahora: la ruta filtra frescura real (macro 72 h) contra el reloj
# del sistema; una fecha fija (27-sep) quedó vieja y el carril macro devolvía 0.
NOW = datetime.now(UTC)


def _client():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    company = Company(ticker="ASTS", name="AST SpaceMobile", exchange="NASDAQ", currency="USD",
                      company_type="holding", valuation_model="unassigned")
    db.add(company)
    db.flush()
    temas = ["lanza un satélite BlueBird", "firma con una operadora europea",
             "recibe permiso de espectro", "presenta resultados trimestrales",
             "amplía su constelación orbital"]
    for i in range(5):
        db.add(NewsEvent(tenant_id=1, company_id=company.id,
                         title=f"AST SpaceMobile {temas[i]}", source="rss",
                         url=f"https://p.example/e{i}", date=NOW - timedelta(hours=i),
                         metadata_={"date_source": "source"}))
    for i in range(3):
        db.add(NewsEvent(tenant_id=1, company_id=None, title=f"mac {i}", source="GDELT",
                         url=f"https://p.example/m{i}", date=NOW - timedelta(minutes=i * 7),
                         metadata_={"news_lane": "macro", "macro_theme": "ormuz"}))
    db.commit()
    app = FastAPI()
    app.include_router(news_module.router, prefix="/api/news")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_pages_do_not_overlap_and_cover_all():
    client = _client()
    first = client.get("/api/news", params={"limit": 3, "offset": 0}).json()
    second = client.get("/api/news", params={"limit": 3, "offset": 3}).json()
    third = client.get("/api/news", params={"limit": 3, "offset": 6}).json()
    ids = [r["id"] for r in first + second + third]
    assert len(first) == 3 and len(second) == 3 and len(third) == 2
    assert len(set(ids)) == 8


def test_lane_filter_is_applied_in_sql():
    client = _client()
    macro = client.get("/api/news", params={"lane": "macro"}).json()
    empresa = client.get("/api/news", params={"lane": "empresa", "limit": 2}).json()
    assert {r["news_lane"] for r in macro} == {"macro"} and len(macro) == 3
    assert all(r["ticker"] == "ASTS" for r in empresa) and len(empresa) == 2


def test_invalid_params_rejected():
    client = _client()
    assert client.get("/api/news", params={"limit": 0}).status_code == 422
    assert client.get("/api/news", params={"limit": 101}).status_code == 422
    assert client.get("/api/news", params={"offset": -1}).status_code == 422
    assert client.get("/api/news", params={"lane": "otro"}).status_code == 422


def test_scan_keyset_sin_offset_y_con_fechas_empatadas(monkeypatch):
    """El barrido por chunks no usa OFFSET (keyset) y no pierde ni repite
    filas con la fecha empatada entre chunks."""
    from sqlalchemy import event

    from app.models.entities import NewsEvent

    monkeypatch.setattr(news_module, "_SCAN_CHUNK", 3)
    client, db = _client_with_db()
    base = NOW - timedelta(days=1)
    # 8 filas: 3 grupos de fecha empatada cruzando los chunks de 3.
    for i in range(8):
        db.add(NewsEvent(tenant_id=1, company_id=None, title=f"k {i}", source="rss",
                         url=f"https://p.example/k{i}",
                         date=base - timedelta(hours=i // 3),
                         metadata_={"news_lane": "macro", "macro_theme": "x"}))
    db.commit()
    statements = []
    event.listen(db.get_bind(), "before_cursor_execute",
                 lambda conn, cursor, statement, parameters, context, executemany: statements.append((statement, parameters)))
    first = client.get("/api/news", params={"limit": 2, "offset": 4, "lane": "macro"}).json()
    assert len(first) == 2
    selects = [(s, p) for s, p in statements if "FROM news_events" in s and "SELECT" in s]
    assert len(selects) >= 2  # hubo mas de un chunk
    # Keyset: ningun chunk barre con OFFSET (sqlite renderiza OFFSET ? pero
    # siempre ligado a 0; el scan viejo ligaba el offset creciente).
    assert all(params[-1] == 0 for _, params in selects)

    # Cobertura completa sin solape paginando de 2 en 2 (8 macro + 3 del fixture).
    seen, off = [], 0
    while True:
        page = client.get("/api/news", params={"limit": 2, "offset": off, "lane": "macro"}).json()
        if not page:
            break
        seen += [r["id"] for r in page]
        off += 2
        if off > 40:
            break
    assert len(seen) == len(set(seen)) == 11


def _client_with_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    for i in range(3):
        db.add(NewsEvent(tenant_id=1, company_id=None, title=f"mac {i}", source="GDELT",
                         url=f"https://p.example/m{i}", date=NOW - timedelta(minutes=i * 7),
                         metadata_={"news_lane": "macro", "macro_theme": "ormuz"}))
    db.commit()
    app = FastAPI()
    app.include_router(news_module.router, prefix="/api/news")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app), db


def test_initial_chunk_dimensionado_a_la_pagina():
    """Portada (limit=11) no barre 200 filas: primer chunk ~3x la pagina,
    con suelo 32 y techo _SCAN_CHUNK para peticiones grandes/offset alto."""
    assert news_module._initial_chunk(11, 0) == 33
    assert news_module._initial_chunk(11, 10) == 63
    assert news_module._initial_chunk(1, 0) == 32
    assert news_module._initial_chunk(100, 0) == news_module._SCAN_CHUNK
    assert news_module._initial_chunk(11, 500) == news_module._SCAN_CHUNK


def test_feed_solo_trae_columnas_que_lee():
    """load_only: el SELECT del feed no trae entidades completas (JSON de
    factores de Company, affected_*/dedup_key de NewsEvent)."""
    from sqlalchemy import event

    client, db = _client_with_db()
    statements = []
    event.listen(db.get_bind(), "before_cursor_execute",
                 lambda conn, cursor, statement, parameters, context, executemany: statements.append(statement))
    body = client.get("/api/news", params={"limit": 2}).json()
    assert len(body) == 2
    selects = [s for s in statements if "FROM news_events" in s and "SELECT" in s]
    assert selects
    joined = " ".join(selects)
    assert "companies.factor_tags" not in joined
    assert "news_events.affected_thesis" not in joined
    assert "news_events.dedup_key" not in joined


def test_noticia_con_fecha_futura_no_encabeza_el_feed():
    # Una fecha de publicacion futura (zona horaria mal etiquetada en el
    # RSS) no es la noticia mas reciente: se sirve cuando su fecha llega,
    # no encabeza el flujo cronologico con un «hace -2 dias».
    client, db = _client_with_db()
    db.add(NewsEvent(tenant_id=1, company_id=None, title="futura",
                     source="rss", url="https://p.example/futura",
                     date=NOW + timedelta(days=2),
                     metadata_={"news_lane": "macro", "macro_theme": "x"}))
    db.commit()
    body = client.get("/api/news", params={"limit": 10}).json()
    assert body and all(r["title"] != "futura" for r in body)
    macro = client.get("/api/news", params={"lane": "macro", "limit": 10}).json()
    assert macro and all(r["title"] != "futura" for r in macro)


def test_quote_landing_no_consume_hueco_de_pagina():
    """Una landing de cotización de Yahoo entre las filas recientes no
    ocupa hueco de página ni se come el evento extra (limit+1) con el
    que el cliente decide si hay página siguiente: antes la barrera del
    frontend la filtraba tras paginar y la página salía corta o el
    «Siguiente» se apagaba con histórico aún sin ver."""
    client, db = _client_with_db()
    company = Company(ticker="HYMC", name="Hycroft Mining", exchange="NASDAQ",
                      currency="USD", company_type="holding",
                      valuation_model="unassigned")
    db.add(company)
    db.flush()
    # Landing por URL /quote/, la más reciente de todas.
    db.add(NewsEvent(tenant_id=1, company_id=company.id,
                     title="Hycroft Mining Holding Corporation (HYMC) Stock Price, News, Quote & History",
                     source="Yahoo Finance",
                     url="https://finance.yahoo.com/quote/HYMC/",
                     date=NOW - timedelta(minutes=1),
                     metadata_={"date_source": "source"}))
    # Landing por plantilla de titular, sin URL de cotización.
    db.add(NewsEvent(tenant_id=1, company_id=company.id,
                     title="Hycroft Mining Holding Corporation (HYMC) Stock Price, News, Quote and History",
                     source="rss", url="https://p.example/landing",
                     date=NOW - timedelta(minutes=2),
                     metadata_={"date_source": "source"}))
    # Artículo real de Yahoo (/news/): NO es landing y sí entra.
    db.add(NewsEvent(tenant_id=1, company_id=company.id,
                     title="Hycroft Mining anuncia resultados de perforación",
                     source="Yahoo Finance",
                     url="https://finance.yahoo.com/news/hycroft-results-123.html",
                     date=NOW - timedelta(minutes=3),
                     metadata_={"date_source": "source"}))
    db.commit()

    # limit=2 (página de 1 + extra): las dos landings no cuentan; llegan
    # el artículo real y una macro del fixture, sin huecos.
    body = client.get("/api/news", params={"limit": 2, "offset": 0}).json()
    assert len(body) == 2
    # Orden cronológico: macro del fixture (ahora) y el artículo real (-3 min);
    # sin el descarte en el barrido, las landings (-1/-2 min) ocuparían la ventana.
    assert "https://finance.yahoo.com/news/hycroft-results-123.html" in [r["url"] for r in body]
    assert all("/quote/" not in (r["url"] or "") for r in body)
    assert all("Stock Price, News, Quote" not in r["title"] for r in body)

    # Paginando de 2 en 2 se cubre todo lo visible sin solape: 1 artículo
    # real + 3 macro del fixture; las landings nunca aparecen.
    seen, off = [], 0
    while True:
        page = client.get("/api/news", params={"limit": 2, "offset": off}).json()
        if not page:
            break
        seen += [r["id"] for r in page]
        off += 2
        assert off <= 20
    assert len(seen) == len(set(seen)) == 4
