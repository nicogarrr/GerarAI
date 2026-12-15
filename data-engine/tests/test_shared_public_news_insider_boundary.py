"""Frontera del fallback publico compartido de noticias e insiders (#6242): solo tests.

Noticias: el analisis manual y las filas marcadas privadas nunca salen de su
tenant, y el fallback solo se activa cuando el tenant no tiene NINGUNA fila
para la consulta (una pagina vacia de un feed propio no se rellena con el de
otro workspace). Insiders: el fallback solo aplica a la primera pagina de un
tenant sin filings y no consulta nada compartido cuando no hay datos.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import insider as insider_mod
from app.api.routes import news as news_module
from app.core.database import get_db
from app.models.entities import (
    Base,
    Company,
    InsiderFiling,
    InsiderTransaction,
    NewsEvent,
    Tenant,
)

NOW = datetime(2026, 10, 9, 12, tzinfo=UTC)


# --- noticias ---------------------------------------------------------------------------
@pytest.fixture()
def news_env():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add_all([Tenant(id=1, external_id="t"), Tenant(id=2, external_id="u")])
    company = Company(
        ticker="AAPL", name="AAPL Inc", exchange="NASDAQ", currency="USD",
        company_type="holding", valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    app = FastAPI()
    app.include_router(news_module.router, prefix="/api/news")

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    yield TestClient(app), db, company.id
    db.close()
    engine.dispose()


def _news(db, company_id, tenant_id, title, source, metadata, url="https://publisher.example/x"):
    db.add(NewsEvent(
        tenant_id=tenant_id, company_id=company_id, title=title, source=source,
        url=url, date=NOW, metadata_=metadata,
    ))
    db.commit()


def _get(client, db, tenant_id, **params):
    db.info["tenant_id"] = tenant_id
    return client.get("/api/news", params={"ticker": "AAPL", **params}).json()


@pytest.mark.parametrize("source", ["manual", "Manual", "MANUAL"])
def test_legacy_manual_row_without_public_marker_is_never_shared(news_env, source):
    """Fila legacy (sin metadata.public): solo ``source`` la delata como manual."""
    client, db, company_id = news_env
    _news(db, company_id, 2, "nota manual legacy", source, {"date_source": "source"}, url=None)
    assert _get(client, db, 1) == []


def test_legacy_public_rows_without_marker_are_shared(news_env):
    client, db, company_id = news_env
    _news(db, company_id, 2, "legacy rss", "rss", {"connector": "rss", "date_source": "source"})
    rows = _get(client, db, 1)
    assert [r["title"] for r in rows] == ["legacy rss"]
    assert rows[0]["shared"] is True


def test_only_the_public_rows_of_a_mixed_tenant_are_shared(news_env):
    client, db, company_id = news_env
    _news(db, company_id, 2, "publica", "rss", {"connector": "rss", "public": True},
          url="https://publisher.example/1")
    _news(db, company_id, 2, "manual", "manual", {"public": False}, url=None)
    _news(db, company_id, 2, "manual legacy", "manual", {}, url=None)
    _news(db, company_id, 2, "marcada privada", "rss", {"connector": "rss", "public": False},
          url="https://publisher.example/2")
    assert [r["title"] for r in _get(client, db, 1)] == ["publica"]


def test_empty_page_of_an_own_feed_is_not_filled_with_another_tenants_feed(news_env):
    """El tenant tiene noticias propias; una pagina vacia no activa el fallback."""
    client, db, company_id = news_env
    _news(db, company_id, 1, "propia", "rss", {"connector": "rss", "public": True},
          url="https://publisher.example/own")
    _news(db, company_id, 2, "ajena", "rss", {"connector": "rss", "public": True},
          url="https://publisher.example/foreign")
    first = _get(client, db, 1)
    assert [r["title"] for r in first] == ["propia"]
    assert first[0]["shared"] is False
    assert _get(client, db, 1, offset=1) == []


def test_own_rows_win_over_the_shared_fallback(news_env):
    client, db, company_id = news_env
    _news(db, company_id, 1, "propia", "rss", {"connector": "rss"}, url="https://publisher.example/o")
    _news(db, company_id, 2, "ajena", "rss", {"connector": "rss"}, url="https://publisher.example/f")
    rows = _get(client, db, 1)
    assert [r["title"] for r in rows] == ["propia"]
    assert rows[0]["shared"] is False


def test_shared_macro_fallback_declares_archive_never_freshness(news_env):
    client, db, _ = news_env
    _news(db, None, 2, "macro publica", "gdelt",
          {"connector": "gdelt", "news_lane": "macro", "macro_theme": "rates", "public": True})
    db.info["tenant_id"] = 1
    rows = client.get("/api/news", params={"lane": "macro"}).json()
    assert [r["title"] for r in rows] == ["macro publica"]
    assert rows[0]["shared"] is True and rows[0]["archive"] is True


def test_shared_company_fallback_is_not_flagged_as_archive(news_env):
    client, db, company_id = news_env
    _news(db, company_id, 2, "publica", "rss", {"connector": "rss", "public": True})
    rows = _get(client, db, 1)
    assert rows[0]["shared"] is True and rows[0]["archive"] is False


def test_no_shared_fallback_without_tenant_context(news_env):
    client, db, company_id = news_env
    _news(db, company_id, 2, "ajena", "rss", {"connector": "rss"})
    db.info.pop("tenant_id", None)
    rows = client.get("/api/news", params={"ticker": "AAPL"}).json()
    assert all(r["shared"] is False for r in rows)


# --- insiders ---------------------------------------------------------------------------
@pytest.fixture()
def insider_env():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add_all([Tenant(id=1, external_id="t"), Tenant(id=2, external_id="u")])
    db.commit()
    app = FastAPI()
    app.include_router(insider_mod.router, prefix="/api/insider")

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    statements: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    insider_mod._first_13f_sync_at.clear()
    db.info["tenant_id"] = 1
    yield TestClient(app), db, statements
    insider_mod._first_13f_sync_at.clear()
    db.close()
    engine.dispose()


def _filing(db, tenant_id, accession, filing_date=date(2024, 3, 1)):
    db.info["tenant_id"] = tenant_id  # la escritura va con el tenant dueño
    filing = InsiderFiling(
        tenant_id=tenant_id, accession_number=accession, form="4", issuer_cik="1234567",
        issuer_ticker="ACME", filing_date=filing_date, parser_version="1.1",
    )
    db.add(filing)
    db.flush()
    db.add(InsiderTransaction(
        tenant_id=tenant_id, filing_id=filing.id, form="4", fingerprint=f"fp-{accession}",
        accession_number=accession, insider="Ana", role="CEO", code="P",
        shares=Decimal("10"), price=Decimal("2"), tx_date=filing_date, issuer_ticker="ACME",
    ))
    db.commit()


def _filings(client, db, **params):
    db.info["tenant_id"] = 1
    return client.get("/api/insider/filings", params={"ticker": "acme", **params}).json()


def test_first_page_of_a_tenant_without_filings_shows_the_shared_ones(insider_env):
    client, db, _ = insider_env
    _filing(db, 2, "0001234567-24-000002")
    out = _filings(client, db)
    assert out["count"] == 1 and out["total"] == 1


def test_later_empty_page_of_a_tenant_without_filings_does_not_show_the_fallback(insider_env):
    client, db, _ = insider_env
    _filing(db, 2, "0001234567-24-000002")
    out = _filings(client, db, offset=1)
    assert out["count"] == 0 and out["total"] == 0 and out["filings"] == []


def test_page_beyond_the_end_of_a_tenant_without_filings_never_leaks_shared_rows(insider_env):
    client, db, _ = insider_env
    for n in range(3):
        _filing(db, 2, f"0001234567-24-00010{n}", filing_date=date(2024, 3, 1 + n))
    out = _filings(client, db, offset=2, limit=1)
    assert out["count"] == 0 and out["total"] == 0


def test_tenant_with_own_filings_never_falls_back(insider_env):
    client, db, _ = insider_env
    _filing(db, 1, "0001234567-24-000001")
    _filing(db, 2, "0001234567-24-000002")
    out = _filings(client, db)
    assert out["total"] == 1
    assert [f["accession_number"] for f in out["filings"]] == ["0001234567-24-000001"]


def test_no_shared_page_query_when_nothing_is_shared_anywhere(insider_env):
    """Sin filings en ningun tenant: pagina + conteo propio + conteo compartido, nada mas."""
    client, db, statements = insider_env
    statements.clear()
    out = _filings(client, db)
    assert out["count"] == 0 and out["total"] == 0
    selects = [s for s in statements if "insider_filings" in s]
    assert len(selects) == 3


def test_shared_insider_filings_count_and_page_unique_accessions(insider_env):
    client, db, _ = insider_env
    db.add(Tenant(id=3, external_id="v"))
    db.commit()
    _filing(db, 2, "0001234567-24-000001", filing_date=date(2024, 3, 3))
    _filing(db, 3, "0001234567-24-000001", filing_date=date(2024, 3, 3))
    _filing(db, 2, "0001234567-24-000002", filing_date=date(2024, 3, 2))
    out = _filings(client, db, limit=2)
    assert out["total"] == 2 and out["count"] == 2
    assert [f["accession_number"] for f in out["filings"]] == ["0001234567-24-000001", "0001234567-24-000002"]
    assert all(row["transaction_count"] == 1 for row in out["filings"])
