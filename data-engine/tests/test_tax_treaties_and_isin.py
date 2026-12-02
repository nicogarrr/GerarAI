"""Tests del fallback de país por prefijo ISIN y convenios BOE ampliados.

Hermético: SQLite en memoria, sin red.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Portfolio, Transaction
from app.services.tax_irpf_filing import (
    DENMARK_MANUAL_REVIEW_REASON,
    TREATY_DIVIDEND_RATES,
    TREATY_RATE_SOURCES,
    build_double_taxation,
)
from app.services.tax_report_service import TaxReportService, _resolve_company_country


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _eur_portfolio(db: Session) -> None:
    db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
    db.commit()


def _company(
    db: Session,
    ticker: str,
    *,
    country: str | None = None,
    isin: str | None = None,
    name: str | None = None,
    exchange: str = "SMART",
    company_type: str = "imported_holding",
    special_risks: list[str] | None = None,
    factor_tags: list[str] | None = None,
) -> Company:
    company = Company(
        ticker=ticker,
        name=name or ticker,
        exchange=exchange,
        currency="EUR",
        sector="S",
        industry="I",
        company_type=company_type,
        valuation_model="unassigned",
        special_sources=[],
        special_risks=special_risks or [],
        factor_tags=factor_tags or [],
        domicile_country=country,
        isin=isin,
    )
    db.add(company)
    db.commit()
    return company


def _div_tx(db: Session, company: Company, gross: str, withheld: str, currency: str = "EUR") -> None:
    day = date(2025, 6, 15)
    db.add(
        Transaction(
            company_id=company.id,
            trade_date=day,
            action="dividend",
            quantity=Decimal("0"),
            price=Decimal(gross),
            fees=Decimal("0"),
            currency=currency,
        )
    )
    if Decimal(withheld) > 0:
        db.add(
            Transaction(
                company_id=company.id,
                trade_date=day,
                action="withholding",
                quantity=Decimal("0"),
                price=Decimal(withheld),
                fees=Decimal("0"),
                currency=currency,
            )
        )
    db.commit()


def _div_bucket(ticker: str, gross: float, withheld: float) -> dict:
    return {
        "ticker": ticker,
        "dividends_base": gross,
        "withholding_base": withheld,
        "missing_fx": False,
        "payments": [],
    }


# --- Fallback de país por prefijo ISIN ---------------------------------------


def test_isin_prefix_fallback_populates_country_when_domicile_missing(db):
    _eur_portfolio(db)
    nesn = _company(db, "NESN.SW", country=None, isin="CH0038863350")
    enel = _company(db, "ENEL.MI", country="", isin="IT0003128367")
    san = _company(db, "SAN", country="??", isin="ES0113900J37")
    _div_tx(db, nesn, "100", "35")
    _div_tx(db, enel, "100", "26")
    _div_tx(db, san, "100", "19")

    report = TaxReportService().compute_report(db, 2025, tme=Decimal("0.19"))
    dt = report["filing"]["double_taxation"]
    assert dt["manual_review"] == []
    assert dt["partial"] is False
    assert dt["spanish_withholding_base"]["amount"] == 19.0
    assert dt["spanish_withholding_base"]["status"] == "calculada"
    by_country = {c["country"]: c for c in dt["countries"]}
    assert by_country["CH"]["treaty_cap_base"] == 15.0
    assert by_country["CH"]["excess_reclaimable_base"] == 20.0
    assert by_country["IT"]["treaty_cap_base"] == 15.0
    assert by_country["IT"]["excess_reclaimable_base"] == 11.0
    assert dt["total_deduction_base"] == 30.0


def test_explicit_domicile_country_takes_precedence_over_isin(db):
    _eur_portfolio(db)
    # ADR de Caimán con ISIN US pero domicilio KY explícito: manda KY.
    baba = _company(
        db,
        "BABA",
        country="KY",
        isin="US01609W1027",
        company_type="china_adr_holding",
    )
    # Empresa con domicilio US explícito e ISIN IE hipotético: manda US.
    us_co = _company(db, "USCO", country="US", isin="IE00B4BNMY34")
    _div_tx(db, baba, "100", "0")
    _div_tx(db, us_co, "100", "15")

    assert _resolve_company_country(baba) == "KY"
    assert _resolve_company_country(us_co) == "US"


@pytest.mark.parametrize("prefix", ["XS", "EU", "EZ", "ZZ", "XX", "XF"])
def test_non_jurisdiction_isin_prefixes_are_excluded(db, prefix):
    _eur_portfolio(db)
    bond = _company(db, f"BND_{prefix}", country=None, isin=f"{prefix}1234567890")
    _div_tx(db, bond, "100", "15")

    assert _resolve_company_country(bond) is None
    report = TaxReportService().compute_report(db, 2025, tme=Decimal("0.19"))
    dt = report["filing"]["double_taxation"]
    assert any(m["ticker"] == f"BND_{prefix}" for m in dt["manual_review"])
    assert dt["total_deduction_base"] is None


def test_malformed_isin_is_ignored(db):
    short = _company(db, "SHORT", country=None, isin="US12345")
    numeric = _company(db, "NUM", country=None, isin="123456789012")
    assert _resolve_company_country(short) is None
    assert _resolve_company_country(numeric) is None


def test_adr_with_us_isin_is_not_misattributed_to_us_while_swiss_is(db):
    _eur_portfolio(db)
    # ADR con señal explícita y sin domicilio: no se atribuye a US.
    adr = _company(
        db,
        "BABA",
        country=None,
        isin="US01609W1027",
        name="Alibaba Group Holding ADR",
        exchange="NYSE",
        company_type="china_adr_holding",
        factor_tags=["china", "adr:8"],
    )
    # Chubb: ISIN suizo CH cotizado en NYSE sin domicilio -> debe ser CH, no US.
    chubb = _company(db, "CB", country=None, isin="CH0044328745", exchange="NYSE")
    # Apple real sin domicilio ni señales ADR -> resuelve a US.
    aapl = _company(db, "AAPL", country=None, isin="US0378331005", exchange="NASDAQ")

    assert _resolve_company_country(adr) is None
    assert _resolve_company_country(chubb) == "CH"
    assert _resolve_company_country(aapl) == "US"

    _div_tx(db, chubb, "100", "35")
    _div_tx(db, aapl, "100", "15")
    report = TaxReportService().compute_report(db, 2025, tme=Decimal("0.19"))
    dt = report["filing"]["double_taxation"]
    assert dt["manual_review"] == []
    by_country = {c["country"]: c for c in dt["countries"]}
    assert by_country["CH"]["treaty_cap_base"] == 15.0
    assert by_country["CH"]["excess_reclaimable_base"] == 20.0
    assert by_country["US"]["treaty_cap_base"] == 15.0


# --- Convenios BOE ampliados --------------------------------------------------


@pytest.mark.parametrize(
    ("country", "expected_rate", "boe_prefix"),
    [
        ("CH", Decimal("0.15"), "BOE-A-2007-6418"),
        ("IT", Decimal("0.15"), "BOE-A-1980-27501"),
        ("SE", Decimal("0.15"), "BOE-A-1977-1910"),
        ("JP", Decimal("0.05"), "BOE-A-2021-2977"),
        ("BE", Decimal("0.15"), "BOE-A-2003-13375"),
        ("PT", Decimal("0.15"), "BOE-A-1995-24001"),
        ("NO", Decimal("0.15"), "BOE-A-2001-678"),
        ("FI", Decimal("0.15"), "BOE-A-2018-7056"),
        ("AU", Decimal("0.15"), "BOE-A-1992-28742"),
    ],
)
def test_expanded_treaties_rates_and_boe_citations(country, expected_rate, boe_prefix):
    assert TREATY_DIVIDEND_RATES[country] == expected_rate
    assert TREATY_RATE_SOURCES[country].startswith(boe_prefix)


def test_switzerland_35_wht_yields_15_cap_and_20_excess_reclaimable():
    result = build_double_taxation(
        [_div_bucket("NESN.SW", 100.0, 35.0)],
        {"NESN.SW": "CH"},
        2025,
        tme=Decimal("0.19"),
    )
    (ch,) = result["countries"]
    assert ch["country"] == "CH"
    assert ch["treaty_rate"] == 0.15
    assert ch["treaty_cap_base"] == 15.0
    assert ch["excess_reclaimable_base"] == 20.0
    assert ch["deduction_base"] == 15.0
    assert result["excess_withholding_reclaimable"] is True
    assert result["manual_review"] == []
    assert result["total_deduction_base"] == 15.0


def test_japan_active_2018_treaty_5pct_cap_and_excess_reclaimable():
    # Japón retiene 15,315 % interno sobre dividendos cotizados; convenio 2018
    # (BOE-A-2021-2977 art. 10.2) fija tope del 5 % → 50 € acreditables y
    # 103,15 € reclamables en origen sobre 1.000 € brutos.
    result = build_double_taxation(
        [_div_bucket("7203.T", 1000.0, 153.15)],
        {"7203.T": "JP"},
        2025,
        tme=Decimal("0.19"),
    )
    (jp,) = result["countries"]
    assert jp["country"] == "JP"
    assert jp["treaty_rate"] == 0.05
    assert jp["treaty_cap_base"] == 50.0
    assert jp["excess_reclaimable_base"] == 103.15
    assert jp["deduction_base"] == 50.0
    assert result["total_deduction_base"] == 50.0


@pytest.mark.parametrize(
    ("country", "ticker", "withheld", "expected_excess"),
    [
        ("IT", "ENEL.MI", 26.0, 11.0),
        ("SE", "ERIC-B.ST", 30.0, 15.0),
        ("BE", "ABI.BR", 30.0, 15.0),
        ("PT", "EDP.LS", 28.0, 13.0),
        ("NO", "EQNR.OL", 25.0, 10.0),
        ("FI", "NOKIA.HE", 35.0, 20.0),
        ("AU", "BHP.AX", 30.0, 15.0),
    ],
)
def test_european_and_au_treaties_compute_0588_and_excess(country, ticker, withheld, expected_excess):
    result = build_double_taxation(
        [_div_bucket(ticker, 100.0, withheld)],
        {ticker: country},
        2025,
        tme=Decimal("0.19"),
    )
    (entry,) = result["countries"]
    assert entry["country"] == country
    assert entry["treaty_cap_base"] == 15.0
    assert entry["deduction_base"] == 15.0
    assert entry["excess_reclaimable_base"] == expected_excess
    assert result["manual_review"] == []
    assert result["total_deduction_base"] == 15.0


def test_denmark_stays_in_manual_review_after_2009_denunciation():
    assert "DK" not in TREATY_DIVIDEND_RATES
    result = build_double_taxation(
        [_div_bucket("NOVO-B.CO", 100.0, 27.0)],
        {"NOVO-B.CO": "DK"},
        2025,
        tme=Decimal("0.19"),
    )
    assert result["countries"] == []
    assert result["partial"] is True
    assert result["total_deduction_base"] is None
    assert result["manual_review"] == [
        {
            "ticker": "NOVO-B.CO",
            "country": "DK",
            "reason": DENMARK_MANUAL_REVIEW_REASON,
        }
    ]
    assert "BOE-A-2008-18633" in result["manual_review"][0]["reason"]


def test_mixed_es_ch_jp_computes_0597_and_0588_together():
    result = build_double_taxation(
        [
            _div_bucket("SAN", 100.0, 19.0),
            _div_bucket("NESN.SW", 100.0, 35.0),
            _div_bucket("7203.T", 100.0, 15.32),
        ],
        {"SAN": "ES", "NESN.SW": "CH", "7203.T": "JP"},
        2025,
        tme=Decimal("0.19"),
    )
    assert result["spanish_withholding_base"]["amount"] == 19.0
    assert result["spanish_withholding_base"]["status"] == "calculada"
    assert result["total_deduction_base"] == 20.0  # 15.0 (CH) + 5.0 (JP)
    assert result["excess_withholding_reclaimable"] is True
