"""Motor de valoración de materias primas: honestidad ante datos incompletos,
periodos incoherentes, supuestos inválidos y trazabilidad de hechos.

Run from data-engine/:
    pytest tests/test_commodity_engine.py -v
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, FinancialFact
from app.valuation.engines.base import ValuationContext
from app.valuation.engines.commodity import CommodityCycleEngine


class _Snap:
    excluded_present: list = []
    coherent = False
    as_of_period = None
    income_statement = None
    balance_sheet = None
    shares_period = None
    warnings: list = []
    facts: dict = {}
    missing_inputs: list = []

    def __init__(self, values):
        self._v = values

    def value(self, metric):
        return self._v.get(metric)

    def fact_ids(self):
        return {}

    def periods(self):
        return {}


@pytest.fixture()
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Company(ticker="GOLD", name="Gold Co", exchange="NYSE", currency="USD",
                      company_type="commodity", valuation_model="commodity",
                      special_sources=[], special_risks=[], factor_tags=[]))
        s.commit()
        yield s


def _facts(db, **over):
    cid = db.query(Company).one().id
    base = {
        "production_volume": ("1000", 2024),
        "cash_cost_per_unit": ("1000", 2024),
        "realized_commodity_price": ("2000", 2024),
        "effective_tax_rate": ("0.25", 2024),
        "commodity_earnings_multiple": ("8", 2024),
    }
    base.update(over)
    ids = {}
    for metric, spec in base.items():
        if spec is None:
            continue
        value, year = spec
        f = FinancialFact(company_id=cid, metric=metric, value=Decimal(value), period=f"FY{year}",
                          fiscal_year=year, confidence=Decimal("0.9"))
        db.add(f)
        db.flush()
        ids[metric] = f.id
    db.commit()
    return ids


def _run(db, shares=100.0, net_debt=50_000.0, price=40.0):
    company = db.query(Company).one()
    snap = _Snap({"shares_diluted": shares, "net_debt": net_debt})
    return CommodityCycleEngine().value(
        ValuationContext(db=db, company=company, snapshot=snap, current_price=price, engine_key="commodity")
    )


def test_happy_path_values_and_ordering(db):
    ids = _facts(db)
    r = _run(db)
    assert r["status"] == "ok" and r["publishable"] is True
    # base: (2000-1000)*1000*(1-.25)=750k; *8=6.0M; -50k net debt => 5.95M / 100 sh = 59,500
    assert r["base_value"] == pytest.approx(59_500.0)
    assert r["bear_value"] < r["base_value"] < r["bull_value"]
    # grid bear: price 1500 -> (500*1000*.75*8 - 50k)/100 = 29,500
    assert r["bear_value"] == pytest.approx(29_500.0)
    assert r["trace"]["fact_ids"]["production_volume"] == ids["production_volume"]
    assert r["trace"]["commodity_input_metrics"]["price"] == "realized_commodity_price"
    assert r["margin_of_safety"] is not None


def test_alias_metric_is_labelled_with_its_real_name(db):
    ids = _facts(db, production_volume=None, sales_volume=("1000", 2024))
    r = _run(db)
    assert r["status"] == "ok"
    assert "production_volume" not in r["trace"]["fact_ids"]
    assert r["trace"]["fact_ids"]["sales_volume"] is not None


def test_price_below_cost_floors_flow_at_zero_never_negative(db):
    _facts(db, realized_commodity_price=("500", 2024))
    r = _run(db, net_debt=0.0)
    assert r["status"] == "ok"
    assert r["base_value"] == pytest.approx(0.0)
    assert r["bear_value"] == pytest.approx(0.0)


def test_missing_net_debt_is_not_treated_as_zero(db):
    _facts(db)
    r = _run(db, net_debt=None)
    assert r["status"] == "insufficient_data" and "net_debt" in r["missing_inputs"]
    assert r["base_value"] is None and r["publishable"] is False


def test_all_missing_inputs_listed(db):
    r = _run(db, shares=None, net_debt=None)
    assert r["status"] == "insufficient_data"
    assert {"production_volume_or_sales_volume", "cash_cost_per_unit", "realized_or_spot_commodity_price",
            "effective_tax_rate", "commodity_earnings_multiple", "shares_diluted", "net_debt"} <= set(r["missing_inputs"])


def test_zero_or_negative_shares_is_missing(db):
    _facts(db)
    assert "shares_diluted" in _run(db, shares=0.0)["missing_inputs"]


def test_mixed_periods_between_volume_cost_and_realized_price_blocks(db):
    _facts(db, cash_cost_per_unit=("1000", 2023))
    r = _run(db)
    assert r["status"] == "insufficient_data"
    assert r["missing_inputs"] == ["consistent_period_volume_cost_price"]


def test_spot_price_may_come_from_another_period(db):
    _facts(db, realized_commodity_price=None, spot_commodity_price=("2000", 2025))
    assert _run(db)["status"] == "ok"


@pytest.mark.parametrize("tax,mult", [("1", "8"), ("-0.1", "8"), ("0.25", "0"), ("0.25", "-3")])
def test_invalid_tax_or_multiple_blocks(db, tax, mult):
    _facts(db, effective_tax_rate=(tax, 2024), commodity_earnings_multiple=(mult, 2024))
    r = _run(db)
    assert r["status"] == "insufficient_data"
    assert r["missing_inputs"] == ["valid_effective_tax_rate_and_commodity_earnings_multiple"]


def test_mixed_quarter_and_fy_same_year_blocks(db):
    _facts(db)
    cost = db.query(FinancialFact).filter(FinancialFact.metric == "cash_cost_per_unit").one()
    cost.period = "Q1 2024"
    cost.fiscal_quarter = "Q1"
    db.commit()
    r = _run(db)
    assert r["status"] == "insufficient_data"
    assert r["missing_inputs"] == ["consistent_period_volume_cost_price"]


def test_respects_as_of_cutoff_no_lookahead(db):
    from datetime import date

    _facts(db)
    cid = db.query(Company).one().id
    for row in db.query(FinancialFact).filter(FinancialFact.company_id == cid).all():
        row.filed = date(2025, 2, 1)
    # Hecho futuro posterior a as_of no debe entrar en la foto historica.
    db.add(
        FinancialFact(
            company_id=cid,
            metric="production_volume",
            value=Decimal("9999"),
            period="FY2025",
            fiscal_year=2025,
            filed=date(2026, 3, 1),
            confidence=Decimal("0.9"),
        )
    )
    db.commit()
    company = db.query(Company).one()
    snap = _Snap({"shares_diluted": 100.0, "net_debt": 50_000.0})
    r = CommodityCycleEngine().value(
        ValuationContext(
            db=db,
            company=company,
            snapshot=snap,
            current_price=40.0,
            engine_key="commodity",
            as_of=date(2025, 6, 1),
        )
    )
    assert r["status"] == "ok"
    assert r["base_value"] == pytest.approx(59_500.0)


_FLOW = ("production_volume", "cash_cost_per_unit", "realized_commodity_price")


def _relabel(db, metric, period, fiscal_quarter=None, fiscal_year=2024):
    row = db.query(FinancialFact).filter(FinancialFact.metric == metric).one()
    row.period = period
    row.fiscal_quarter = fiscal_quarter
    row.fiscal_year = fiscal_year
    db.commit()


def _relabel_all(db, period, fiscal_quarter=None, fiscal_year=2024):
    for metric in _FLOW:
        _relabel(db, metric, period, fiscal_quarter, fiscal_year)


def test_ttm_flow_facts_with_same_label_are_consistent(db):
    _facts(db)
    _relabel_all(db, "TTM Q2 2024")
    r = _run(db)
    assert r["status"] == "ok"
    assert r["base_value"] == pytest.approx(59_500.0)


def test_ttm_cost_against_annual_volume_blocks(db):
    _facts(db)
    _relabel(db, "cash_cost_per_unit", "TTM 2024")
    r = _run(db)
    assert r["status"] == "insufficient_data"
    assert r["missing_inputs"] == ["consistent_period_volume_cost_price"]


def test_quarter_in_period_text_without_fiscal_quarter_is_consistent(db):
    _facts(db)
    _relabel_all(db, "Q2 2024")
    r = _run(db)
    assert r["status"] == "ok"
    assert r["base_value"] == pytest.approx(59_500.0)


def test_different_quarters_in_period_text_block(db):
    _facts(db)
    _relabel_all(db, "Q2 2024")
    _relabel(db, "cash_cost_per_unit", "Q3 2024")
    r = _run(db)
    assert r["status"] == "insufficient_data"
    assert r["missing_inputs"] == ["consistent_period_volume_cost_price"]


def test_nonstandard_fiscal_quarter_is_kept_as_its_own_label(db):
    _facts(db)
    _relabel_all(db, "FY2024H1", "H1")
    assert _run(db)["status"] == "ok"
    _relabel(db, "cash_cost_per_unit", "FY2024H2", "H2")
    r = _run(db)
    assert r["status"] == "insufficient_data"
    assert r["missing_inputs"] == ["consistent_period_volume_cost_price"]


def test_annual_marker_in_fiscal_quarter_is_treated_as_fy(db):
    _facts(db)
    _relabel_all(db, "FY2024", "ANNUAL")
    assert _run(db)["status"] == "ok"


def test_without_fiscal_year_the_period_text_is_the_key(db):
    _facts(db)
    _relabel_all(db, "FY2024", None, fiscal_year=None)
    assert _run(db)["status"] == "ok"
    _relabel(db, "cash_cost_per_unit", "FY2023", None, fiscal_year=None)
    r = _run(db)
    assert r["status"] == "insufficient_data"
    assert r["missing_inputs"] == ["consistent_period_volume_cost_price"]


def _bal(fiscal_year, period=None, quarter=None, metric="net_debt"):
    return FinancialFact(
        metric=metric, value=Decimal("1"), period=period or (f"FY{fiscal_year}" if fiscal_year else None),
        fiscal_year=fiscal_year, fiscal_quarter=quarter,
    )


def _run_snap(db, snap):
    company = db.query(Company).one()
    return CommodityCycleEngine().value(
        ValuationContext(db=db, company=company, snapshot=snap, current_price=40.0, engine_key="commodity")
    )


def _run_with_balance(db, shares_year, debt_year, **kw):
    snap = _Snap({"shares_diluted": 100.0, "net_debt": 50_000.0})
    snap.facts = {
        "shares_diluted": _bal(shares_year, metric="shares_diluted", **kw),
        "net_debt": _bal(debt_year, **kw),
    }
    return _run_snap(db, snap)


def test_balance_in_anchor_year_is_ok_and_traced(db):
    _facts(db)
    r = _run_with_balance(db, 2024, 2024)
    assert r["status"] == "ok"
    anchor = r["trace"]["period_anchor"]
    assert anchor["fiscal_year"] == 2024 and anchor["kind"] == "FY"
    assert anchor["balance_inputs"]["net_debt"]["same_fiscal_year_as_anchor"] is True
    assert anchor["balance_inputs"]["shares_diluted"]["same_fiscal_year_as_anchor"] is True


def test_net_debt_from_another_year_is_refused_not_mixed(db):
    _facts(db)
    r = _run_with_balance(db, 2024, 2025)
    assert r["status"] == "insufficient_data" and r["publishable"] is False
    assert r["missing_inputs"] == ["net_debt_in_anchor_period"]
    assert r["base_value"] is None
    bal = r["trace"]["period_anchor"]["balance_inputs"]
    assert bal["net_debt"]["fiscal_year"] == 2025
    assert bal["shares_diluted"]["same_fiscal_year_as_anchor"] is True


def test_shares_from_another_year_is_refused_when_not_substituted(db):
    _facts(db)
    r = _run_with_balance(db, 2023, 2024)
    assert r["missing_inputs"] == ["shares_diluted_in_anchor_period"]


def test_both_out_of_anchor_are_listed_in_order(db):
    _facts(db)
    r = _run_with_balance(db, 2025, 2025)
    assert r["missing_inputs"] == ["shares_diluted_in_anchor_period", "net_debt_in_anchor_period"]


def test_missing_fiscal_year_falls_back_to_period_text_like_sector_engines(db):
    _facts(db)
    _relabel_all(db, "FY2024", fiscal_year=None)
    snap = _Snap({"shares_diluted": 100.0, "net_debt": 50_000.0})
    snap.facts = {"shares_diluted": _bal(None, "FY2024", metric="shares_diluted"), "net_debt": _bal(None, "FY2024")}
    assert _run_snap(db, snap)["status"] == "ok"
    snap.facts["net_debt"] = _bal(None, "FY2023")
    r = _run_snap(db, snap)
    assert r["missing_inputs"] == ["net_debt_in_anchor_period"]


def test_fact_without_any_period_is_unverified_not_refused(db):
    _facts(db)
    snap = _Snap({"shares_diluted": 100.0, "net_debt": 50_000.0})
    snap.facts = {"shares_diluted": _bal(None, None, metric="shares_diluted"), "net_debt": _bal(None, None)}
    r = _run_snap(db, snap)
    assert r["status"] == "ok"
    assert r["trace"]["period_anchor"]["balance_inputs"]["net_debt"]["same_fiscal_year_as_anchor"] is None


def test_absent_snapshot_fact_is_unverified_not_refused(db):
    _facts(db)
    r = _run(db)
    assert r["status"] == "ok"
    assert r["trace"]["period_anchor"]["balance_inputs"]["net_debt"]["same_fiscal_year_as_anchor"] is None


def test_quarterly_anchor_requires_same_quarter_balance(db):
    _facts(db)
    _relabel_all(db, "Q2 2024", "Q2")
    assert _run_with_balance(db, 2024, 2024, period="Q2 2024", quarter="Q2")["trace"]["period_anchor"]["kind"] == "Q"
    assert _run_with_balance(db, 2024, 2024, period="Q3 2024", quarter="Q3")["status"] == "insufficient_data"
    assert _run_with_balance(db, 2024, 2025, period="Q2 2025", quarter="Q2")["status"] == "insufficient_data"


def test_real_builder_latest_10q_shares_do_not_block_commodity(db):
    """Interaccion con el builder real: un 10-Q posterior sustituye las acciones a proposito."""
    from datetime import date

    from app.valuation.financial_snapshot import FinancialSnapshot, FinancialSnapshotBuilder

    _facts(db)
    company = db.query(Company).one()
    annual = FinancialFact(metric="shares_diluted", period="2024-12-31:FY", value=Decimal("100"), unit="shares",
                           fiscal_year=2024, fiscal_quarter="FY", source_type="SEC", filed=date(2025, 2, 27))
    quarter = FinancialFact(metric="shares_diluted", period="2025-06-30:Q2", value=Decimal("110"), unit="shares",
                            fiscal_year=2025, fiscal_quarter="Q2", source_type="SEC", filed=date(2025, 8, 1))
    debt = _bal(2024, "2024-12-31:FY")
    snap = FinancialSnapshot(facts={"shares_diluted": annual, "net_debt": debt}, shares_period=annual.period)
    pool = {"shares_diluted": [quarter]}
    FinancialSnapshotBuilder._latest_share_count(db, company, snap, lambda m: pool.get(m, []), date(2025, 9, 1))
    assert snap.shares_fiscal_year and snap.facts["shares_diluted"] is quarter
    r = _run_snap(db, snap)
    assert r["status"] == "ok"
    bal = r["trace"]["period_anchor"]["balance_inputs"]
    assert bal["shares_diluted"]["exempt"] == "latest_report_shares_substituted_on_purpose"
    assert bal["shares_diluted"]["period"] == "2025-06-30:Q2"
    assert bal["net_debt"]["same_fiscal_year_as_anchor"] is True
    # La deuda neta de otro ejercicio sigue bloqueando aunque las acciones esten sustituidas.
    snap.facts["net_debt"] = _bal(2025, "2025-06-30:Q2", "Q2")
    assert _run_snap(db, snap)["missing_inputs"] == ["net_debt_in_anchor_period"]
