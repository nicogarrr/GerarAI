"""El motor bancario deriva ROTE y crecimiento del tangible book, con guardas.

Antes: el banco exigia ROTE/ROE y crecimiento del libro ya calculados como
facts del ejercicio del balance; sin esos tags caia en «insufficient» aunque
hubiera beneficio y tangible book de dos ejercicios (la via que aseguradoras
ya tenian). Y sin guardas de escala: ROTE 14, CoE 10 y g 3 (en % en vez de
fraccion) superaban CoE > g y publicaban un P/B plausible sobre otra escala;
un tangible book negativo publicaba valores negativos.
"""

import math
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, FinancialFact
from app.valuation.engines.base import ValuationContext
from app.valuation.engines.sector_specific import BankValuationEngine, _bank_guard_failures


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with Session(eng) as session:
        session.info["tenant_id"] = 2
        yield session
    eng.dispose()


def _bank(db, facts):
    company = Company(ticker="BNKX", name="Bank X", exchange="NYSE", currency="USD", sector="Financials",
                      industry="Banks - Regional", company_type="bank",
                      valuation_model="bank_residual_income",
                      special_sources=[], special_risks=[], factor_tags=[])
    db.add(company)
    db.flush()
    for metric, year, quarter, value, unit in facts:
        db.add(FinancialFact(
            company_id=company.id, metric=metric, value=Decimal(str(value)), unit=unit,
            period=f"{year}-12-31:FY" if quarter == "FY" else f"{year}{quarter}",
            fiscal_year=year, fiscal_quarter=quarter, source_type="SEC",
        ))
    db.commit()
    return company


BASE = [
    ("tangible_book_value", 2025, "FY", 1050, "USD"),
    ("tangible_book_value", 2024, "FY", 1000, "USD"),
    ("net_income", 2025, "FY", 147, "USD"),
    ("shares_diluted", 2025, "FY", 100, "shares"),
    ("cost_of_equity", 2025, "FY", 0.10, "decimal"),
]

DECLARED = [
    ("tangible_book_value", 2025, "FY", 1000, "USD"),
    ("shares_diluted", 2025, "FY", 100, "shares"),
    ("return_on_tangible_equity", 2025, "FY", 0.14, "decimal"),
    ("cost_of_equity", 2025, "FY", 0.10, "decimal"),
    ("book_value_growth", 2025, "FY", 0.03, "decimal"),
]


def _value(db, company):
    return BankValuationEngine().value(
        ValuationContext(db=db, company=company, snapshot=None, current_price=12.0, engine_key="bank")
    )


def test_deriva_rote_y_crecimiento_y_los_declara(db):
    out = _value(db, _bank(db, BASE))
    assert out["status"] == "ok", out.get("missing_inputs")
    assert out["publishable"] is True
    # g = 1050/1000 - 1 = 5 %; ROTE = 147 / 1025; P/B = (ROTE - g) / (CoE - g).
    rote = 147 / 1025
    assert out["base_value"] == pytest.approx(10.5 * (rote - 0.05) / 0.05)
    methods = {item["metric"]: item for item in out.get("estimated_inputs") or []}
    assert methods["roe"]["status"] == "calculado"
    assert methods["roe"]["value"] == pytest.approx(rote)
    assert "libro tangible medio" in methods["roe"]["method"]
    assert methods["book_value_growth"]["value"] == pytest.approx(0.05)
    assumptions = out["trace"]["assumptions"]
    assert assumptions["growth_source"] == "derived_from_facts"
    assert assumptions["roe_source"] == "derived_from_facts"


def test_publicado_manda_sobre_el_derivado(db):
    facts = [*BASE, ("return_on_tangible_equity", 2025, "FY", 0.12, "decimal"),
             ("book_value_growth", 2025, "FY", 0.02, "decimal")]
    out = _value(db, _bank(db, facts))
    assert out["status"] == "ok", out.get("missing_inputs")
    methods = {item["metric"] for item in out.get("estimated_inputs") or []}
    assert "roe" not in methods and "book_value_growth" not in methods
    assert out["trace"]["assumptions"]["growth_source"] == "financial_facts"


def test_sin_tangible_del_ejercicio_anterior_dice_por_que(db):
    facts = [row for row in BASE if not (row[0] == "tangible_book_value" and row[1] == 2024)]
    out = _value(db, _bank(db, facts))
    assert out["status"] == "insufficient_data"
    assert "roe" in out["missing_inputs"] and "book_value_growth" in out["missing_inputs"]
    assert "2024" in out["trace"]["derivation_gaps"]["roe"]


def test_ancla_trimestral_no_deriva_anual(db):
    facts = [
        ("tangible_book_value", 2025, "Q3", 1050, "USD"),
        ("tangible_book_value", 2024, "FY", 1000, "USD"),
        ("net_income", 2025, "Q3", 37, "USD"),
        ("shares_diluted", 2025, "Q3", 100, "shares"),
        ("cost_of_equity", 2025, "FY", 0.10, "decimal"),
    ]
    out = _value(db, _bank(db, facts))
    assert out["status"] == "insufficient_data"
    assert "ancla no anual" in out["trace"]["derivation_gaps"]["book_value_growth"]


def test_crecimiento_derivado_que_iguala_al_coe_se_rechaza_con_cifras(db):
    facts = [("tangible_book_value", 2025, "FY", 1100, "USD"), *BASE[1:]]
    out = _value(db, _bank(db, facts))
    assert out["status"] == "insufficient_data"
    assert out["publishable"] is False
    assert "cost_of_equity_above_book_value_growth" in out["missing_inputs"]
    assert out["trace"]["inputs"]["book_value_growth"] == pytest.approx(0.10)
    methods = {item["metric"] for item in out["trace"].get("estimated_inputs") or []}
    assert "book_value_growth" in methods


@pytest.mark.parametrize(
    ("patch", "failure"),
    [
        # Tasas en % en vez de fraccion: antes publicaba P/B = (14-3)/(10-3).
        ({"return_on_tangible_equity": 14, "cost_of_equity": 10, "book_value_growth": 3},
         "roe_within_minus_100_to_100_percent"),
        ({"tangible_book_value": -1000}, "positive_tangible_book_value"),
        ({"return_on_tangible_equity": 1.4}, "roe_within_minus_100_to_100_percent"),
        ({"cost_of_equity": 0.45}, "cost_of_equity_within_0_to_30_percent"),
        ({"book_value_growth": -0.40}, "book_value_growth_above_minus_25_percent"),
    ],
)
def test_guardas_rechazan_y_nombran(db, patch, failure):
    facts = [
        (metric, year, quarter, patch.get(metric, value), unit)
        for metric, year, quarter, value, unit in DECLARED
    ]
    out = _value(db, _bank(db, facts))
    assert out["status"] == "insufficient_data"
    assert out["publishable"] is False
    assert failure in out["missing_inputs"]
    assert failure in out["trace"]["guard_failures"]


def test_guardas_no_finitos():
    failures = _bank_guard_failures(
        tangible_book=math.inf, shares=math.nan, roe=math.nan, cost_equity=math.inf, growth=math.nan
    )
    assert failures == [
        "positive_tangible_book_value",
        "positive_shares_diluted",
        "roe_within_minus_100_to_100_percent",
        "cost_of_equity_within_0_to_30_percent",
        "book_value_growth_above_minus_25_percent",
    ]
    assert _bank_guard_failures(
        tangible_book=1000, shares=100, roe=0.14, cost_equity=0.10, growth=0.03
    ) == []
