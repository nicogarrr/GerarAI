"""#6298 (solo tests): fechas de catalizadores inferidas (cadencias SEC/earnings/dividendos) y anunciadas en notas IR."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Document, Tenant
from app.models.entities import Base, DividendRecord, EarningsDate
from app.services import official_catalysts
from app.services.thesis_service import ThesisService

TODAY = date.today()


def d(days: int) -> date:
    return TODAY + timedelta(days=days)


# --- funciones puras -------------------------------------------------------------------------------


def test_cadence_next_needs_two_distinct_dates():
    assert ThesisService._cadence_next([], TODAY) is None
    assert ThesisService._cadence_next([d(-30)], TODAY) is None
    assert ThesisService._cadence_next([d(-30), d(-30)], TODAY) is None


@pytest.mark.parametrize("gap", [5, 19, 401, 700])
def test_cadence_next_ignores_gaps_outside_20_to_400_days(gap):
    assert ThesisService._cadence_next([d(-gap - 10), d(-10)], TODAY) is None


@pytest.mark.parametrize("gap", [20, 400])
def test_cadence_next_accepts_the_boundary_gaps(gap):
    last = d(-1)
    assert ThesisService._cadence_next([last - timedelta(days=gap), last], TODAY) == last + timedelta(days=gap)


def test_cadence_next_uses_the_median_gap_of_the_last_five_dates():
    last = d(-10)
    # huecos 30, 60, 90 -> mediana 60
    dates = [last - timedelta(days=180), last - timedelta(days=150), last - timedelta(days=90), last]
    assert ThesisService._cadence_next(dates, TODAY) == last + timedelta(days=60)


def test_cadence_next_only_looks_at_the_last_five_dates():
    last = d(-10)
    recent = [last - timedelta(days=30 * k) for k in range(4, -1, -1)]  # 5 fechas, huecos de 30
    ancient = [recent[0] - timedelta(days=100 * k) for k in range(1, 10)]  # huecos de 100
    assert ThesisService._cadence_next(sorted(ancient) + recent, TODAY) == last + timedelta(days=30)


def test_cadence_next_window_of_five_dates_excludes_the_sixth_oldest():
    last = d(-10)
    gaps_newest_first = [100, 100, 30, 30, 30]  # 6 fechas: la mas antigua queda fuera de la ventana
    dates = [last]
    for gap in gaps_newest_first:
        dates.append(dates[-1] - timedelta(days=gap))
    # ventana de 5 fechas: huecos 100, 100, 30, 30 -> mediana (indice 2) = 100
    assert ThesisService._cadence_next(sorted(dates), TODAY) == last + timedelta(days=100)


def test_cadence_next_window_of_five_dates_includes_the_fifth_newest():
    last = d(-10)
    gaps_newest_first = [30, 30, 100, 100]  # justo 5 fechas: huecos 30, 30, 100, 100 -> mediana 100
    dates = [last]
    for gap in gaps_newest_first:
        dates.append(dates[-1] - timedelta(days=gap))
    assert ThesisService._cadence_next(sorted(dates), TODAY) == last + timedelta(days=100)


def test_cadence_next_returns_the_first_future_occurrence_and_never_a_past_one():
    last = d(-100)
    assert ThesisService._cadence_next([last - timedelta(days=30), last], TODAY) == last + timedelta(days=120)
    # demasiado antigua: tras 4 saltos sigue en el pasado -> None
    old = d(-1000)
    assert ThesisService._cadence_next([old - timedelta(days=30), old], TODAY) is None


def test_filing_cadence_next_without_dates_is_none():
    assert ThesisService._filing_cadence_next([], TODAY) is None


def test_filing_cadence_next_is_ninety_days_after_the_latest_report():
    assert ThesisService._filing_cadence_next([d(-30)], TODAY) == d(60)
    assert ThesisService._filing_cadence_next([d(-30), d(-300)], TODAY) == d(60)


def test_filing_cadence_next_rolls_forward_past_quarters():
    assert ThesisService._filing_cadence_next([d(-100)], TODAY) == d(80)


def test_filing_cadence_next_beyond_180_days_is_none():
    assert ThesisService._filing_cadence_next([d(200)], TODAY) is None
    assert ThesisService._filing_cadence_next([d(91)], TODAY) is None


def test_filing_cadence_next_at_exactly_180_days_is_kept():
    assert ThesisService._filing_cadence_next([d(90)], TODAY) == d(180)


@pytest.mark.parametrize("text", [None, "", "Resultados sin fecha", "Q3 2026"])
def test_announced_date_without_a_date_is_none(text):
    assert ThesisService._announced_date(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Co to Announce Results on Monday, August 10, 2026", date(2026, 8, 10)),
        ("Co results on DECEMBER 3, 2026", date(2026, 12, 3)),
        ("Co results on january 5, 2027", date(2027, 1, 5)),
        ("Resultados 2026-11-05 tras cierre", date(2026, 11, 5)),
    ],
)
def test_announced_date_parses_month_names_and_iso(text, expected):
    assert ThesisService._announced_date(text) == expected


@pytest.mark.parametrize("text", ["Results on February 30, 2026", "Fecha 2026-13-45", "Results on May 5, 1999"])
def test_announced_date_invalid_dates_are_none(text):
    assert ThesisService._announced_date(text) is None


def test_announced_date_month_name_wins_over_iso():
    assert ThesisService._announced_date("Results on March 3, 2027 (2026-01-01)") == date(2027, 3, 3)


# --- con base de datos ------------------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    tenant = Tenant(external_id="t1", name="Main")
    other = Tenant(external_id="t2", name="Other")
    db.add_all([tenant, other])
    db.flush()
    db.info["tenant_id"] = tenant.id
    company = Company(
        ticker="INFR", name="Infr Inc", exchange="NASDAQ", currency="USD", sector="Tech",
        industry="Software", company_type="mature", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    monkeypatch.setattr(official_catalysts, "catalysts_for", lambda _db, _co: [])
    yield SimpleNamespaceEnv(db, tenant.id, other.id, company)
    db.close()
    engine.dispose()


class SimpleNamespaceEnv:
    def __init__(self, db, tenant_id, other_id, company):
        self.db, self.tenant_id, self.other_id, self.company = db, tenant_id, other_id, company

    def catalysts(self):
        return ThesisService()._catalysts({}, db=self.db, company=self.company)

    def doc(self, title, source_type, *, days_ago=0, url="https://x.example/doc", tenant=None):
        self.db.add(Document(
            tenant_id=tenant or self.tenant_id, company_id=self.company.id, title=title,
            source_type=source_type, source_url=url, published_at=datetime.now(UTC) - timedelta(days=days_ago),
            metadata_={},
        ))
        self.db.commit()

    def ir(self, days_ahead, **kw):
        when = d(days_ahead)
        self.doc(f"Infr to Announce Results on {when.strftime('%B %d, %Y')}", "IR", **kw)

    def sec_quarters(self, *days_ago, title="10-Q"):
        for n in days_ago:
            self.doc(f"{title} presentado {n}", "SEC", days_ago=n)

    def past_earnings(self, *days_ago):
        for n in days_ago:
            self.db.add(EarningsDate(ticker="INFR", event_date=d(-n), source=f"s{n}", source_label="Y"))
        self.db.commit()

    def past_dividends(self, *days_ago):
        for n in days_ago:
            self.db.add(DividendRecord(tenant_id=self.tenant_id, company_id=self.company.id, ex_date=d(-n),
                                       amount=Decimal("0.4"), currency="USD", source=f"y{n}"))
        self.db.commit()


def test_ir_announcement_is_used_and_labelled_as_announced_not_estimated(env):
    env.ir(30)
    [item] = env.catalysts()
    assert item["source"] == "ir_announcement"
    assert item["date"] == d(30).isoformat()
    assert item["label"] == "Resultados con fecha anunciada en nota IR"
    assert "estimated" not in item
    assert item["url"] == "https://x.example/doc"
    assert item["basis"].startswith("Infr to Announce Results on")


def test_ir_announcement_picks_the_nearest_future_date(env):
    env.ir(200)
    env.ir(15)
    env.ir(90)
    assert [c["date"] for c in env.catalysts()] == [d(15).isoformat()]


@pytest.mark.parametrize(("days", "included"), [(0, False), (-3, False), (1, True), (400, True), (401, False)])
def test_ir_announcement_window_is_after_today_up_to_400_days(env, days, included):
    env.ir(days)
    assert (len(env.catalysts()) == 1) is included


def test_ir_announcement_without_url_has_no_url_key(env):
    env.ir(30, url=None)
    [item] = env.catalysts()
    assert "url" not in item


def test_ir_announcement_basis_is_truncated_to_200_chars(env):
    when = d(30).strftime("%B %d, %Y")
    env.doc("Announce Results on " + when + " " + "x" * 400, "IR")
    [item] = env.catalysts()
    assert len(item["basis"]) == 200


def test_only_ir_documents_with_result_keywords_count(env):
    when = d(30).strftime("%B %d, %Y")
    env.doc(f"Infr to hold investor day on {when}", "IR")  # sin palabra clave
    env.doc(f"Infr announces results on {when}", "SEC")  # no es IR
    assert env.catalysts() == []
    env.doc(f"Infr earnings call on {when}", "IR")
    assert [c["source"] for c in env.catalysts()] == ["ir_announcement"]


def test_ir_announcement_of_another_tenant_is_readable(env):
    env.db.info["tenant_id"] = env.other_id
    env.ir(30, tenant=env.other_id)
    env.db.info["tenant_id"] = env.tenant_id
    assert [c["source"] for c in env.catalysts()] == ["ir_announcement"]


def test_sec_cadence_is_estimated_and_uses_only_10q_10k_sec_documents(env):
    env.sec_quarters(270, 180, 90)
    env.doc("8-K presentado", "SEC", days_ago=5)
    env.doc("10-Q de otra fuente", "IR", days_ago=5)
    [item] = env.catalysts()
    assert item["source"] == "sec_filing_cadence"
    assert item["estimated"] is True
    assert item["label"] == "Próximo informe periódico (estimado)"
    assert item["date"] == ThesisService._filing_cadence_next([d(-90)], TODAY).isoformat()
    assert date.fromisoformat(item["date"]) > TODAY


def test_sec_documents_that_are_not_periodic_reports_give_no_estimate(env):
    env.doc("8-K presentado", "SEC", days_ago=30)
    assert env.catalysts() == []


def test_sec_cadence_accepts_10k_titles(env):
    env.sec_quarters(60, title="10-K")
    assert [c["source"] for c in env.catalysts()] == ["sec_filing_cadence"]


def test_earnings_cadence_is_estimated_from_past_dates(env):
    env.past_earnings(270, 180, 90)
    [item] = env.catalysts()
    assert item["source"] == "earnings_cadence"
    assert item["estimated"] is True
    assert item["label"] == "Próximos resultados (estimado)"
    assert item["date"] == ThesisService._cadence_next([d(-270), d(-180), d(-90)], TODAY).isoformat()
    assert date.fromisoformat(item["date"]) > TODAY


def test_earnings_cadence_needs_two_past_dates(env):
    env.past_earnings(90)
    assert env.catalysts() == []


def test_dividend_cadence_is_estimated_from_past_ex_dates(env):
    env.past_dividends(270, 180, 90)
    [item] = env.catalysts()
    assert item["source"] == "dividend_cadence"
    assert item["estimated"] is True
    assert item["label"] == "Próxima fecha ex-dividendo (estimada)"
    assert date.fromisoformat(item["date"]) > TODAY


def test_dividend_cadence_needs_two_past_dates_and_ignores_other_companies(env):
    env.past_dividends(90)
    assert env.catalysts() == []


def test_inference_order_ir_over_sec_over_earnings_over_dividends(env):
    env.past_dividends(270, 180, 90)
    assert [c["source"] for c in env.catalysts()] == ["dividend_cadence"]
    env.past_earnings(270, 180, 90)
    assert [c["source"] for c in env.catalysts()] == ["earnings_cadence"]
    env.sec_quarters(270, 180, 90)
    assert [c["source"] for c in env.catalysts()] == ["sec_filing_cadence"]
    env.ir(45)
    assert [c["source"] for c in env.catalysts()] == ["ir_announcement"]


def test_a_real_future_date_suppresses_every_inference(env):
    env.sec_quarters(270, 180, 90)
    env.past_earnings(270, 180, 90)
    env.past_dividends(270, 180, 90)
    env.ir(45)
    env.db.add(EarningsDate(ticker="INFR", event_date=d(20), source="real", source_label="Y"))
    env.db.commit()
    cats = env.catalysts()
    assert [c["source"] for c in cats] == ["earnings_calendar"]
    assert not any(c.get("estimated") for c in cats)


# --- veracidad: nunca una fecha pasada como estimada ----------------------------------------------


@pytest.mark.parametrize("days", [810, 811, 900, 1000, 3000])
def test_filing_cadence_next_never_returns_a_date_in_the_past(days):
    result = ThesisService._filing_cadence_next([d(-days)], TODAY)
    assert result is None or result > TODAY


def test_filing_cadence_next_with_a_very_old_report_is_none():
    assert ThesisService._filing_cadence_next([d(-1000)], TODAY) is None


def test_filing_cadence_next_last_reachable_quarter_is_still_returned():
    # 1 + 8 saltos de 90 d desde el ultimo informe: 810 d.
    assert ThesisService._filing_cadence_next([d(-719)], TODAY) == d(1)
    assert ThesisService._filing_cadence_next([d(-720)], TODAY) == d(90)
    assert ThesisService._filing_cadence_next([d(-810)], TODAY) is None  # caeria hoy: no es futuro


def test_catalysts_do_not_publish_a_past_estimated_filing_date(env):
    env.sec_quarters(1000, 1090, 1180)
    assert env.catalysts() == []


def test_sec_fallback_states_its_basis(env):
    env.sec_quarters(270, 180, 90)
    [item] = env.catalysts()
    assert item["basis"] == "intervalo entre los últimos 10-Q/10-K"


def test_earnings_cadence_states_its_basis(env):
    env.past_earnings(270, 180, 90)
    [item] = env.catalysts()
    assert item["basis"] == "intervalo entre resultados anteriores"


def test_dividend_cadence_states_its_basis(env):
    env.past_dividends(270, 180, 90)
    [item] = env.catalysts()
    assert item["basis"] == "intervalo entre dividendos anteriores"


def test_earnings_today_is_a_real_upcoming_date_not_a_cadence_input(env):
    env.past_earnings(180, 90)
    env.db.add(EarningsDate(ticker="INFR", event_date=TODAY, source="hoy", source_label="Y"))
    env.db.commit()
    cats = env.catalysts()
    assert [c["source"] for c in cats] == ["earnings_calendar"]
    assert cats[0]["date"] == TODAY.isoformat()


def test_earnings_cadence_rolls_forward_to_the_first_future_date(env):
    env.past_earnings(90, 60)  # huecos de 30: -30 y 0 ya no son futuro
    [item] = env.catalysts()
    assert item["source"] == "earnings_cadence"
    assert item["date"] == d(30).isoformat()
