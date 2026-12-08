"""Ke CAPM del SOTP: mismos gates que el WACC estandar (tenant, fecha, beta plausible)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.entities import FinancialFact, Tenant
from app.services.expert_team import sotp_valuer as svc
from tests.test_sotp_valuer_cobertura import T1, _company, _fact, db  # noqa: F401

TODAY = date(2026, 12, 8)


def _inputs(db, company, period="2026-11-01:Q4", beta=1.5, rf=0.04, erp=0.05, crp=0.01):
    _fact(db, company, "risk_free_rate", rf, period)
    _fact(db, company, "beta", beta, period)
    _fact(db, company, "equity_risk_premium", erp, period)
    if crp is not None:
        _fact(db, company, "country_risk_premium", crp, period)


def test_fresh_inputs_give_the_ke_and_name_the_beta_date(db):
    company = _company(db)
    _inputs(db, company)
    rate, text = svc._capm_cost_of_equity(db, company, today=TODAY)
    assert rate == pytest.approx(0.125)
    assert "beta de 2026-11-01" in text


def test_missing_country_premium_stays_zero_and_declared(db):
    company = _company(db)
    _inputs(db, company, crp=None)
    rate, text = svc._capm_cost_of_equity(db, company, today=TODAY)
    assert rate == pytest.approx(0.115) and "+ 0.00%" in text


@pytest.mark.parametrize("beta", [0.19, 3.01, -0.5])
def test_an_implausible_beta_gives_no_ke(db, beta):
    company = _company(db)
    _inputs(db, company, beta=beta)
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is None


@pytest.mark.parametrize("beta", [0.2, 3.0])
def test_the_beta_range_is_closed(db, beta):
    company = _company(db)
    _inputs(db, company, beta=beta, rf=0.08, erp=0.05, crp=0.0)
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is not None


def test_an_input_older_than_the_age_limit_gives_no_ke(db):
    company = _company(db)
    old = TODAY - timedelta(days=svc.CAPM_INPUT_MAX_AGE_DAYS + 1)
    _inputs(db, company, period=f"{old.isoformat()}:Q4")
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is None


def test_an_input_exactly_at_the_age_limit_still_counts(db):
    company = _company(db)
    edge = TODAY - timedelta(days=svc.CAPM_INPUT_MAX_AGE_DAYS)
    _inputs(db, company, period=f"{edge.isoformat()}:Q4")
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is not None


def test_a_future_dated_fact_is_skipped_for_the_latest_valid_one(db):
    company = _company(db)
    _inputs(db, company)
    _fact(db, company, "beta", 3.0, "2026-12-20:Q4")  # posterior a today: lookahead
    rate, _ = svc._capm_cost_of_equity(db, company, today=TODAY)
    assert rate == pytest.approx(0.125)


def test_a_fact_without_a_date_is_ignored(db):
    company = _company(db)
    _inputs(db, company, period="FY")
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is None


def test_today_defaults_to_the_real_date(db):
    company = _company(db)
    day = date.today().isoformat()
    _inputs(db, company, period=f"{day}:Q4")
    assert svc._capm_cost_of_equity(db, company) is not None


def test_facts_of_another_tenant_are_not_read(db):
    db.add(Tenant(id=2, external_id="t2"))
    db.flush()
    company = _company(db)
    _inputs(db, company, beta=1.0)
    db.info["tenant_id"] = 2
    other = FinancialFact(
        company_id=company.id,
        metric="beta",
        value=Decimal("2.5"),
        unit="USD",
        period="2026-11-15:Q4",
        source_type="SEC",
        is_reported=True,
        tenant_id=2,
    )
    db.add(other)
    db.flush()
    db.info["tenant_id"] = T1
    rate, _ = svc._capm_cost_of_equity(db, company, today=TODAY)
    assert rate == pytest.approx(0.04 + 1.0 * 0.05 + 0.01)


def test_missing_required_input_gives_no_ke(db):
    company = _company(db)
    _fact(db, company, "risk_free_rate", 0.04, "2026-11-01:Q4")
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is None


def test_sotp_anchors_uses_its_own_today_for_the_capm_age(db, monkeypatch):
    from tests.test_sotp_valuer_cobertura import _patch_report

    company = _company(db)
    _fact(db, company, "risk_free_rate", 0.04, "2026-11-01:Q4")
    _fact(db, company, "beta", 2.0, "2026-11-01:Q4")
    _fact(db, company, "equity_risk_premium", 0.035, "2026-11-01:Q4")
    _patch_report(monkeypatch, {"market": {}, "estimates": {"annual": []}})
    fresh = svc.sotp_anchors(db, company, today=date(2026, 11, 8))
    stale = svc.sotp_anchors(db, company, today=date(2028, 1, 1))
    assert fresh["discount_rate"] == pytest.approx(0.11)
    assert stale["discount_rate"] != pytest.approx(0.11)


@pytest.mark.parametrize(("rf", "erp"), [(0.01, 0.01), (0.2, 0.2)])
def test_a_ke_outside_the_sanity_band_gives_none(db, rf, erp):
    company = _company(db)
    _inputs(db, company, rf=rf, erp=erp, crp=0.0)
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is None


@pytest.mark.parametrize("period", ["2025-07-01:Q3", "2027-01-01:Q1", "FY"])
def test_a_country_premium_that_is_stale_future_or_undated_gives_no_ke_not_zero(db, period):
    # main daria Ke = 4% + 1.5*5% + 10% = 21.5%; poner 0 en silencio lo bajaria a 11.5%.
    company = _company(db)
    _inputs(db, company, crp=None)
    _fact(db, company, "country_risk_premium", 0.10, period)
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is None


def test_a_current_country_premium_is_used_even_with_an_older_stale_one(db):
    company = _company(db)
    _inputs(db, company, crp=None)
    _fact(db, company, "country_risk_premium", 0.10, "2025-01-01:Q1")
    _fact(db, company, "country_risk_premium", 0.02, "2026-11-01:Q4")
    rate, _ = svc._capm_cost_of_equity(db, company, today=TODAY)
    assert rate == pytest.approx(0.04 + 1.5 * 0.05 + 0.02)


def test_the_most_recent_dated_row_decides_and_an_older_one_is_not_used_as_fallback(db):
    # La fila datada mas reciente manda: si es vieja (>400 d) el insumo falta, aunque haya
    # una anterior; no se salta hacia atras buscando otra.
    company = _company(db)
    _inputs(db, company)
    for metric, value in (("beta", 1.5),):
        _fact(db, company, metric, value, "2025-06-01:Q2")
    # fila reciente valida + fila vieja distinta: manda la reciente
    _fact(db, company, "beta", 3.0, "2024-01-01:Q1")
    rate, _ = svc._capm_cost_of_equity(db, company, today=TODAY)
    assert rate == pytest.approx(0.125)


def test_the_capm_query_applies_tenant_filters_to_financial_fact(db, monkeypatch):
    import app.core.tenancy as tenancy

    calls = []
    real = tenancy.tenant_filters

    def spy(session, *models):
        calls.append(models)
        return real(session, *models)

    monkeypatch.setattr(tenancy, "tenant_filters", spy)
    company = _company(db)
    _inputs(db, company)
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is not None
    assert calls and all(FinancialFact in models for models in calls)


def test_a_null_value_on_the_latest_row_makes_the_input_absent(db, monkeypatch):
    # financial_facts.value es NOT NULL en el esquema: se simula la fila con un doble.
    from types import SimpleNamespace

    company = _company(db)
    _inputs(db, company)
    real = db.scalars

    def scalars(stmt, *a, **kw):
        if "'beta'" in str(stmt.compile(compile_kwargs={"literal_binds": True})):
            row = SimpleNamespace(period="2026-11-20:Q4", value=None, id=99)
            return SimpleNamespace(all=lambda: [row])
        return real(stmt, *a, **kw)

    monkeypatch.setattr(db, "scalars", scalars)
    assert svc._capm_cost_of_equity(db, company, today=TODAY) is None
