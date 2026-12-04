"""El 10-K que la ventana general de 20 filings no trae se encola aparte.

Sin el segundo sondeo solo de periodicos, un emisor con muchos 8-K/SC 13G
recientes (NVDA: su 10-K de feb-2026) nunca encolaba su informe anual.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company
from app.workers import dramatiq_app as actors


def _item(url, form):
    return SimpleNamespace(url=url, title=form, published_at=None, metadata={"form": form})


@pytest.fixture
def env(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = "tenant-test"
    db.add(
        Company(
            ticker="T0",
            name="Co",
            exchange="NYSE",
            currency="USD",
            sector="Tech",
            industry="SW",
            cik="1000",
            company_type="operating",
            valuation_model="unassigned",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
    )
    db.commit()
    calls: list[dict] = []
    sent: list[tuple] = []
    state = {"periodic_error": False, "periodic_errors": []}
    general = [_item("https://sec.gov/8k-1", "8-K"), _item("https://sec.gov/10q", "10-Q")]
    periodic = [_item("https://sec.gov/10q", "10-Q"), _item("https://sec.gov/10k", "10-K")]

    class Service:
        async def poll_sec(self, cik, *, ticker, limit, forms=None):
            calls.append({"forms": forms, "limit": limit, "ticker": ticker, "cik": cik})
            if forms is None:
                return SimpleNamespace(items=general, errors=[], status="ok")
            if state["periodic_error"]:
                raise RuntimeError("boom")
            return SimpleNamespace(items=periodic, errors=state["periodic_errors"], status="ok")

        def ingest_news_result(self, *a, **k):
            return {"created": 0}

    monkeypatch.setattr(actors, "_session", lambda *a: db)
    monkeypatch.setattr(actors, "_companies", lambda *a: [SimpleNamespace(ticker="T0", cik="1000")])
    monkeypatch.setattr(actors, "_redis_client", lambda: None)
    monkeypatch.setattr(actors.settings, "sec_document_jobs_enabled", True)
    monkeypatch.setattr(actors, "_document_ingest_excluded", lambda *a: False)
    monkeypatch.setattr(actors.process_document, "send", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(actors.refresh_sec_filings, "send", lambda **k: None)
    monkeypatch.setattr("app.services.feed_ingestion_service.FeedIngestionService", Service)
    return SimpleNamespace(calls=calls, sent=sent, state=state, general=general)


def test_periodic_10k_outside_general_window_is_enqueued(env):
    result = actors.refresh_sec_filings.fn(tenant_id=1, user_id="u")
    urls = sorted(args[2] for args in env.sent)
    assert "https://sec.gov/10k" in urls
    # Sin duplicados: el 10-Q presente en ambos sondeos se encola una sola vez.
    assert urls == ["https://sec.gov/10k", "https://sec.gov/10q", "https://sec.gov/8k-1"]
    assert result["documents_queued"] == 3


def test_periodic_poll_uses_only_periodic_forms_and_small_limit(env):
    actors.refresh_sec_filings.fn(tenant_id=1, user_id="u")
    periodic_calls = [c for c in env.calls if c["forms"] is not None]
    assert len(periodic_calls) == 1
    assert set(periodic_calls[0]["forms"]) == {"10-K", "10-Q", "20-F", "40-F"}
    assert periodic_calls[0]["limit"] == 6
    assert len([c for c in env.calls if c["forms"] is None]) == 1


def test_periodic_poll_failure_does_not_break_general_poll(env):
    env.state["periodic_error"] = True
    result = actors.refresh_sec_filings.fn(tenant_id=1, user_id="u")
    assert sorted(args[2] for args in env.sent) == ["https://sec.gov/10q", "https://sec.gov/8k-1"]
    assert any("RuntimeError" in e["message"] for e in result["errors"])


def test_no_periodic_poll_when_document_jobs_disabled(env, monkeypatch):
    monkeypatch.setattr(actors.settings, "sec_document_jobs_enabled", False)
    actors.refresh_sec_filings.fn(tenant_id=1, user_id="u")
    assert all(c["forms"] is None for c in env.calls)
    assert env.sent == []


def test_periodic_10k_goes_first_when_document_budget_is_filled(env, monkeypatch):
    """Con el tope por pasada lleno, los periodicos pasan antes que los 8-K."""
    monkeypatch.setattr(actors.settings, "document_enqueue_max_per_poll", 1)
    result = actors.refresh_sec_filings.fn(tenant_id=1, user_id="u")
    assert [args[2] for args in env.sent] == ["https://sec.gov/10k"]
    assert result["documents_queued"] == 1
    assert result["documents_enqueue_capped"] is True


def test_periodic_poll_errors_propagate_to_result(env):
    env.state["periodic_errors"] = ["http 500"]
    result = actors.refresh_sec_filings.fn(tenant_id=1, user_id="u")
    assert {"ticker": "T0", "source": "sec", "message": "http 500"} in result["errors"]


def test_periodic_poll_uses_company_ticker_and_cik(env):
    actors.refresh_sec_filings.fn(tenant_id=1, user_id="u")
    periodic_call = next(c for c in env.calls if c["forms"] is not None)
    assert periodic_call["ticker"] == "T0"
    assert periodic_call["cik"] == "1000"
