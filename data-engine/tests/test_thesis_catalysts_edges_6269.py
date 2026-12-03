"""Bordes de ThesisService._catalysts y del backfill de bulk_approve_theses (#6269, solo tests)."""

from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base, DividendRecord, EarningsDate
from app.services import official_catalysts
from app.services.thesis_service import ThesisService

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "bulk_approve_theses.py"
TODAY = date.today()


def _company(ticker: str) -> Company:
    return Company(
        ticker=ticker, name=f"{ticker} Inc", exchange="NASDAQ", currency="USD", sector="Tech",
        industry="Software", company_type="mature", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    )


@pytest.fixture
def env(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    tenant = Tenant(external_id="t1", name="Main")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    company = _company("CATA")
    db.add(company)
    db.flush()
    official: list[dict] = []
    monkeypatch.setattr(official_catalysts, "catalysts_for", lambda _db, _company: list(official))
    yield SimpleEnv(db, tenant.id, company, official)
    db.close()
    engine.dispose()


class SimpleEnv:
    def __init__(self, db, tenant_id, company, official):
        self.db, self.tenant_id, self.company, self.official = db, tenant_id, company, official

    def catalysts(self, evidence=None):
        return ThesisService()._catalysts(evidence or {}, db=self.db, company=self.company)

    def earnings(self, days: int, **kw):
        self.db.add(EarningsDate(ticker="CATA", event_date=TODAY + timedelta(days=days),
                                 source=kw.pop("source", "yahoo"), source_label="Yahoo", **kw))
        self.db.commit()

    def dividend(self, days: int):
        self.db.add(DividendRecord(tenant_id=self.tenant_id, company_id=self.company.id,
                                   ex_date=TODAY + timedelta(days=days), amount=Decimal("0.4"),
                                   currency="USD", source="yfinance"))
        self.db.commit()


def _dates(cats, source):
    return [c["date"] for c in cats if c["source"] == source]


def test_only_future_earnings_appear_and_the_nearest_wins(env):
    env.earnings(-30)
    assert env.catalysts() == []  # solo una pasada: nada
    env.earnings(40, source="a")
    env.earnings(10, source="b")
    assert _dates(env.catalysts(), "earnings_calendar") == [(TODAY + timedelta(days=10)).isoformat()]


def test_earnings_today_still_counts_as_upcoming(env):
    env.earnings(0)
    assert _dates(env.catalysts(), "earnings_calendar") == [TODAY.isoformat()]


def test_earnings_calendar_row_carries_session_and_fiscal_label_only_when_present(env):
    env.earnings(5, session="AMC", fiscal_label="Q4 2026")
    item = env.catalysts()[0]
    assert item["time"] == "AMC" and item["fiscal_label"] == "Q4 2026"
    env.db.query(EarningsDate).delete()
    env.earnings(6)
    bare = env.catalysts()[0]
    assert "time" not in bare and "fiscal_label" not in bare


def test_only_future_ex_dividend_appears_and_the_nearest_wins(env):
    env.dividend(-10)
    assert env.catalysts() == []
    env.dividend(50)
    env.dividend(20)
    cats = env.catalysts()
    assert _dates(cats, "dividend_calendar") == [(TODAY + timedelta(days=20)).isoformat()]
    assert cats[0]["label"] == "Próxima fecha ex-dividendo"


def test_ex_dividend_today_counts_and_other_company_does_not(env):
    other = _company("OTHR")
    env.db.add(other)
    env.db.flush()
    env.db.add(DividendRecord(tenant_id=env.tenant_id, company_id=other.id,
                              ex_date=TODAY + timedelta(days=3), amount=Decimal("1"),
                              currency="USD", source="yfinance"))
    env.db.commit()
    assert env.catalysts() == []
    env.dividend(0)
    assert _dates(env.catalysts(), "dividend_calendar") == [TODAY.isoformat()]


def test_other_ticker_earnings_are_ignored(env):
    env.db.add(EarningsDate(ticker="OTHR", event_date=TODAY + timedelta(days=5), source="yahoo",
                            source_label="Yahoo"))
    env.db.commit()
    assert env.catalysts() == []


def test_evidence_earnings_skip_the_earnings_table_lookup(env):
    env.earnings(10)  # fecha distinta en la tabla
    evidence = {"sources": {"earnings": {"status": "ok", "next_date": "2031-01-15", "time": "BMO",
                                         "eps_forecast": 1.25, "confirmed": True}}}
    cats = env.catalysts(evidence)
    earnings = [c for c in cats if c["label"] == "Próximos resultados"]
    assert [c["date"] for c in earnings] == ["2031-01-15"]
    assert earnings[0]["time"] == "BMO" and earnings[0]["eps_forecast"] == 1.25


def test_evidence_earnings_do_not_query_earnings_dates_at_all(env, monkeypatch):
    env.earnings(10)
    seen = []
    real_scalar = env.db.scalar

    def spy(statement, *a, **kw):
        seen.append(str(statement))
        return real_scalar(statement, *a, **kw)

    monkeypatch.setattr(env.db, "scalar", spy)
    env.catalysts({"sources": {"earnings": {"status": "ok", "next_date": "2031-01-15"}}})
    assert not any("earnings_dates" in sql for sql in seen)
    seen.clear()
    env.catalysts({"sources": {"earnings": {"status": "error", "next_date": "2031-01-15"}}})
    assert any("earnings_dates" in sql for sql in seen)  # sin evidencia valida si consulta


@pytest.mark.parametrize(
    "earnings",
    [{"status": "ok"}, {"status": "error", "next_date": "2031-01-15"}, {"next_date": "2031-01-15"}],
)
def test_incomplete_evidence_earnings_fall_back_to_calendar(env, earnings):
    env.earnings(10)
    cats = env.catalysts({"sources": {"earnings": earnings}})
    assert _dates(cats, "earnings_calendar") == [(TODAY + timedelta(days=10)).isoformat()]


def test_official_catalysts_dedupe_by_label_casefold_and_date(env):
    env.official[:] = [
        {"title": "Acuerdo con Acme", "kind": "contrato", "date": "2026-12-01", "url": "https://x/1"},
        {"title": "ACUERDO CON ACME", "kind": "contrato", "date": "2026-12-01", "url": "https://x/2"},
        {"title": "Acuerdo con Acme", "kind": "contrato", "date": "2027-01-01", "url": "https://x/3"},
        {"title": "Sin fecha", "kind": "jv"},
        {"title": "Sin fecha", "kind": "jv"},
    ]
    cats = env.catalysts()
    assert [(c["label"], c.get("date")) for c in cats] == [
        ("Acuerdo con Acme", "2026-12-01"),
        ("Acuerdo con Acme", "2027-01-01"),
        ("Sin fecha", None),
    ]
    assert cats[0]["url"] == "https://x/1"  # gana la primera


def test_same_label_and_date_as_a_dated_item_does_not_merge_with_undated(env):
    env.official[:] = [
        {"title": "Igual", "kind": "jv", "date": "2026-12-01"},
        {"title": "Igual", "kind": "jv"},
    ]
    assert len(env.catalysts()) == 2


def test_official_catalyst_fields_and_label_fallbacks(env):
    env.official[:] = [
        {"title": "  Contrato grande  ", "kind": "contrato", "date": "2026-12-01",
         "url": "https://x/c", "amount_for_company": "US$200 million"},
        {"title": "", "kind": "subvencion"},
        {"title": "   ", "kind": "desconocido"},
        {"title": "T" * 300, "kind": "jv"},
    ]
    cats = env.catalysts()
    assert cats[0] == {"label": "Contrato grande", "source": "official_catalyst", "date": "2026-12-01",
                       "url": "https://x/c", "amount": "US$200 million"}
    assert cats[1] == {"label": "Catalizador oficial (subvención o adjudicación)", "source": "official_catalyst"}
    assert cats[2]["label"] == "Catalizador oficial (catalizador oficial)"
    assert cats[3]["label"] == "T" * 140
    assert all(c["source"] == "official_catalyst" for c in cats)


def test_official_catalysts_are_capped_at_four(env):
    env.official[:] = [{"title": f"Cat {i}", "kind": "jv", "date": f"2026-12-0{i}"} for i in range(1, 7)]
    cats = env.catalysts()
    assert [c["label"] for c in cats] == ["Cat 1", "Cat 2", "Cat 3", "Cat 4"]


def test_total_catalysts_are_capped_at_five_keeping_reliability_order(env):
    env.official[:] = [{"title": f"Cat {i}", "kind": "jv", "date": f"2026-12-0{i}"} for i in range(1, 7)]
    env.earnings(10, confirmed=True)
    env.dividend(20)
    cats = env.catalysts()
    assert len(cats) == 5
    assert [c["label"] for c in cats] == ["Próximos resultados", "Cat 1", "Cat 2", "Cat 3", "Cat 4"]
    assert "dividend_calendar" not in {c["source"] for c in cats}  # el 6.º se descarta


def test_without_db_or_company_only_evidence_earnings_are_returned():
    svc = ThesisService()
    evidence = {"sources": {"earnings": {"status": "ok", "next_date": "2031-01-15"}}}
    assert [c["date"] for c in svc._catalysts(evidence)] == ["2031-01-15"]
    assert svc._catalysts({}) == []
    assert svc._catalysts(None) == []


@pytest.fixture
def bulk():
    spec = importlib.util.spec_from_file_location("bulk_approve_edges_6269", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _thesis(env, company, version, status, catalysts=None):
    row = ThesisVersion(tenant_id=env.tenant_id, company_id=company.id, version=version, status=status,
                        thesis_markdown="#", executive_summary="x", catalysts=catalysts)
    env.db.add(row)
    env.db.commit()
    return row


def test_backfill_ignores_drafts_and_only_fills_latest_published_or_final(env, bulk):
    env.earnings(10)  # CATA tiene un catalizador real
    final_old = _thesis(env, env.company, 1, "final")
    draft_new = _thesis(env, env.company, 2, "draft")
    only_draft = _company("DRFT")
    env.db.add(only_draft)
    env.db.flush()
    _thesis(env, only_draft, 1, "draft")
    env.db.add(EarningsDate(ticker="DRFT", event_date=TODAY + timedelta(days=9), source="yahoo",
                            source_label="Yahoo"))
    env.db.commit()

    dry = bulk._backfill_catalysts(env.db, env.tenant_id, None, confirm=False)
    assert dry["candidates"] == 1
    assert [u["ticker"] for u in dry["updated"]] == ["CATA"]
    assert dry["updated"][0]["version"] == 1 and dry["updated"][0]["status"] == "final"
    env.db.refresh(final_old)
    assert not final_old.catalysts  # dry-run no persiste

    done = bulk._backfill_catalysts(env.db, env.tenant_id, None, confirm=True)
    assert done["updated"] == ["CATA"]
    env.db.refresh(final_old)
    env.db.refresh(draft_new)
    assert final_old.catalysts and final_old.catalysts[0]["source"] == "earnings_calendar"
    assert not draft_new.catalysts  # el borrador nunca se rellena
    assert env.db.query(ThesisVersion).filter_by(company_id=only_draft.id).one().catalysts in (None, [])


def test_backfill_also_covers_published_and_skips_insufficient_data(env, bulk):
    env.earnings(10)
    published = _thesis(env, env.company, 1, "published")
    other = _company("INSF")
    env.db.add(other)
    env.db.flush()
    _thesis(env, other, 1, "insufficient_data")
    env.db.add(EarningsDate(ticker="INSF", event_date=TODAY + timedelta(days=9), source="yahoo",
                            source_label="Yahoo"))
    env.db.commit()
    result = bulk._backfill_catalysts(env.db, env.tenant_id, None, confirm=True)
    assert result["updated"] == ["CATA"]
    env.db.refresh(published)
    assert published.catalysts


def test_backfill_keeps_existing_catalysts_and_reports_companies_without_real_ones(env, bulk):
    kept = _thesis(env, env.company, 1, "final", catalysts=[{"label": "Ya estaba", "source": "x"}])
    empty = _company("EMPT")
    env.db.add(empty)
    env.db.flush()
    _thesis(env, empty, 1, "final")
    result = bulk._backfill_catalysts(env.db, env.tenant_id, None, confirm=True)
    assert result == {"candidates": 0, "updated": [], "without_real_catalysts": ["EMPT"]}
    env.db.refresh(kept)
    assert kept.catalysts == [{"label": "Ya estaba", "source": "x"}]


def test_backfill_ticker_filter_and_tenant_scope(env, bulk):
    env.earnings(10)
    _thesis(env, env.company, 1, "final")
    other_tenant = Tenant(external_id="t2", name="Other")
    env.db.add(other_tenant)
    env.db.flush()
    other = _company("OTHR")
    env.db.add(other)
    env.db.flush()
    env.db.add(EarningsDate(ticker="OTHR", event_date=TODAY + timedelta(days=4), source="yahoo",
                            source_label="Yahoo"))
    env.db.commit()
    env.db.info["tenant_id"] = other_tenant.id  # escribe como su dueno
    env.db.add(ThesisVersion(tenant_id=other_tenant.id, company_id=other.id, version=1, status="final",
                             thesis_markdown="#", executive_summary="x"))
    env.db.commit()
    env.db.info["tenant_id"] = env.tenant_id
    assert bulk._backfill_catalysts(env.db, env.tenant_id, {"OTHR"}, confirm=False)["candidates"] == 0
    assert [u["ticker"] for u in bulk._backfill_catalysts(env.db, env.tenant_id, {"CATA"}, confirm=False)["updated"]] == ["CATA"]
    assert [u["ticker"] for u in bulk._backfill_catalysts(env.db, env.tenant_id, None, confirm=False)["updated"]] == ["CATA"]


def test_backfill_fills_newest_published_and_newest_final_even_if_final_is_newer(env, bulk):
    """#6301: la publicada que se muestra se rellena aunque haya una final mas nueva."""
    env.earnings(10)
    old = _thesis(env, env.company, 1, "published")
    new = _thesis(env, env.company, 2, "final")
    result = bulk._backfill_catalysts(env.db, env.tenant_id, None, confirm=True)
    assert result["updated"] == ["CATA", "CATA"]
    env.db.refresh(old)
    env.db.refresh(new)
    assert new.catalysts and old.catalysts


def test_backfill_skips_older_versions_of_the_same_status(env, bulk):
    env.earnings(10)
    stale = _thesis(env, env.company, 1, "published")
    newest = _thesis(env, env.company, 2, "published")
    result = bulk._backfill_catalysts(env.db, env.tenant_id, None, confirm=True)
    assert result["updated"] == ["CATA"]
    env.db.refresh(stale)
    env.db.refresh(newest)
    assert newest.catalysts and not stale.catalysts
