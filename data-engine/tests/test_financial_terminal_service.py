"""FinancialTerminalService contracts: dedupe by source priority, window, honesty.

The terminal series feed the company UI: a restated fact must show once
(filing beats vendor; a empate, la ingesta mas reciente), the years window
must hold, periodicity filters must be exact, and missing metrics are
reported as missing - never fabricated with empty or zero series dressed
up as data.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.models.entities import Base, CalculatedMetric, Company, CorporateAction, Document, FinancialFact
from app.services.financial_terminal_service import FinancialTerminalService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="AAA", name="AAA", exchange="NASDAQ", currency="USD",
        sector="S", industry="I", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _fact(db, company, *, metric="revenue", period, fiscal_year, value, quarter=None, when=None):
    fact = FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(str(value)),
        unit="USD", period=period, fiscal_year=fiscal_year, fiscal_quarter=quarter,
        source_type="seed", is_reported=True,
    )
    db.add(fact)
    db.flush()
    if when is not None:
        fact.created_at = when
        db.flush()
    db.commit()
    return fact


def _calculated(db, company, *, metric="roic", period, fiscal_year, value, status="ok"):
    row = CalculatedMetric(
        company_id=company.id, metric=metric,
        value=None if value is None else Decimal(str(value)),
        unit="decimal", period=period, fiscal_year=fiscal_year,
        status=status, formula="test", numerator=None, denominator=None,
    )
    db.add(row)
    db.commit()
    return row


def test_restated_fact_dedupes_latest_wins(db):
    company = _company(db)
    old = _fact(db, company, period="FY2024", fiscal_year=2024, value=100,
                when=datetime(2026, 1, 1, tzinfo=UTC))
    new = _fact(db, company, period="FY2024", fiscal_year=2024, value=110,
                when=datetime(2026, 2, 1, tzinfo=UTC))
    result = FinancialTerminalService().build(db, company, metrics=["revenue"])
    series = result["metrics"][0]["series"]
    assert len(series) == 1
    assert series[0]["id"] == new.id
    assert series[0]["value"] == new.value


def test_duplicate_period_filing_beats_vendor(db):
    """MSFT/V tenian dos «Deuda total» para el mismo FY: la del filing (SEC)
    y la refundicion del proveedor (FMP). Una sola fila y gana el filing,
    aunque el proveedor se ingeste despues."""
    company = _company(db)
    sec = _fact(db, company, metric="total_debt", period="2026-06-30:FY", fiscal_year=2026,
                value="31070000000", when=datetime(2026, 1, 1, tzinfo=UTC))
    sec.source_type = "SEC"
    fmp = _fact(db, company, metric="total_debt", period="2026-06-30:FY", fiscal_year=2026,
                value="40290000000", when=datetime(2026, 2, 1, tzinfo=UTC))
    fmp.source_type = "FMP"
    fmp.is_reported = False
    db.commit()
    result = FinancialTerminalService().build(db, company, metrics=["total_debt"])
    series = result["metrics"][0]["series"]
    assert len(series) == 1
    assert series[0]["id"] == sec.id
    assert series[0]["source"]["type"] == "SEC"


def test_duplicate_period_vendor_wins_when_no_filing(db):
    """Sin filing, la refundicion mas reciente del proveedor es la fila."""
    company = _company(db)
    old = _fact(db, company, metric="total_debt", period="2026-06-30:FY", fiscal_year=2026,
                value="100", when=datetime(2026, 1, 1, tzinfo=UTC))
    old.source_type = "FMP"
    new = _fact(db, company, metric="total_debt", period="2026-06-30:FY", fiscal_year=2026,
                value="110", when=datetime(2026, 2, 1, tzinfo=UTC))
    new.source_type = "FMP"
    new.is_reported = False
    db.commit()
    result = FinancialTerminalService().build(db, company, metrics=["total_debt"])
    series = result["metrics"][0]["series"]
    assert len(series) == 1
    assert series[0]["id"] == new.id
def test_fcf_missing_reason_points_at_capex(db):
    """Hallazgo 7: hay CFO pero no capex -> el FCF no se deriva ni se
    sustituye por cero; la tarjeta explica por que falta."""
    company = _company(db)
    _fact(db, company, metric="operating_cash_flow", period="FY2024", fiscal_year=2024, value=100)
    result = FinancialTerminalService().build(db, company, metrics=["free_cash_flow"])
    metric = result["metrics"][0]
    assert metric["status"] == "missing"
    assert metric["missing_reason"] is not None
    assert "capex" in metric["missing_reason"]


def test_capex_missing_reason_for_banks(db):
    """JPM: los bancos no reportan capex desglosado en XBRL (companyfacts
    no tiene ningun tag de capex para JPM, verificado 2026-10-18)."""
    company = _company(db)
    company.industry = "Banks - Diversified"
    db.commit()
    result = FinancialTerminalService().build(db, company, metrics=["capital_expenditure"])
    metric = result["metrics"][0]
    assert metric["status"] == "missing"
    assert "bancos" in metric["missing_reason"].lower()


def test_missing_metric_without_known_reason_stays_generic(db):
    company = _company(db)
    result = FinancialTerminalService().build(db, company, metrics=["revenue"])
    assert result["metrics"][0]["missing_reason"] is None


def test_years_window_excludes_older_facts(db):
    company = _company(db)
    _fact(db, company, period="FY2020", fiscal_year=2020, value=1)
    _fact(db, company, period="FY2024", fiscal_year=2024, value=2)
    result = FinancialTerminalService().build(db, company, metrics=["revenue"], years=3)
    series = result["metrics"][0]["series"]
    assert [row["period"] for row in series] == ["FY2024"]
    assert result["range"] == {"from_fiscal_year": 2022, "to_fiscal_year": 2024}


def test_periodicity_filter_is_exact(db):
    company = _company(db)
    _fact(db, company, period="FY2024", fiscal_year=2024, value=10)
    _fact(db, company, period="Q1-2024", fiscal_year=2024, value=3, quarter="Q1")
    annual = FinancialTerminalService().build(
        db, company, metrics=["revenue"], periodicity="annual"
    )
    assert [row["period"] for row in annual["metrics"][0]["series"]] == ["FY2024"]
    quarterly = FinancialTerminalService().build(
        db, company, metrics=["revenue"], periodicity="quarterly"
    )
    assert [row["period"] for row in quarterly["metrics"][0]["series"]] == ["Q1-2024"]
    with pytest.raises(ValueError, match="periodicity"):
        FinancialTerminalService().build(db, company, metrics=["revenue"], periodicity="weekly")


def test_missing_metric_is_reported_never_fabricated(db):
    company = _company(db)
    _fact(db, company, period="FY2024", fiscal_year=2024, value=10)
    result = FinancialTerminalService().build(
        db, company, metrics=["revenue", "free_cash_flow"]
    )
    by_metric = {item["metric"]: item for item in result["metrics"]}
    assert by_metric["revenue"]["status"] == "available"
    assert by_metric["free_cash_flow"]["status"] == "missing"
    assert by_metric["free_cash_flow"]["series"] == []
    assert result["coverage"]["missing"] == ["free_cash_flow"]
    assert result["coverage"]["percent"] == 50.0

def test_calculated_without_inputs_is_missing_not_available(db):
    """Prod ASTS: ROIC figuraba «disponible / 1 periodo» y el cuerpo decia
    «Sin observaciones». La fila persistida por el calculo sin entradas
    (value=None, period "unknown") es trazabilidad, no una observacion:
    status y periods se derivan de observaciones validas."""
    company = _company(db)
    _calculated(db, company, metric="roic", period="unknown", fiscal_year=None, value=None, status="unavailable")
    result = FinancialTerminalService().build(db, company, metrics=["roic"])
    metric = result["metrics"][0]
    assert metric["status"] == "missing"
    assert metric["periods"] == 0
    assert metric["series"] == []


def test_calculated_with_real_period_but_null_value_is_missing(db):
    """Owner earnings y margenes de ASTS: «disponible» con unico valor N/D.
    Una fila con periodo real pero valor nulo tampoco es una observacion."""
    company = _company(db)
    _calculated(db, company, metric="owner_earnings", period="FY2025", fiscal_year=2025, value=None, status="unavailable")
    result = FinancialTerminalService().build(db, company, metrics=["owner_earnings"])
    metric = result["metrics"][0]
    assert metric["status"] == "missing"
    assert metric["periods"] == 0
    assert metric["series"] == []


def test_valid_calculated_rows_still_count(db):
    """El filtro no se lleva observaciones reales: una calculada con valor
    y una de trazabilidad conviven; solo cuenta la valida."""
    company = _company(db)
    _calculated(db, company, metric="roic", period="FY2025", fiscal_year=2025, value="0.12")
    _calculated(db, company, metric="roic", period="unknown", fiscal_year=None, value=None, status="unavailable")
    result = FinancialTerminalService().build(db, company, metrics=["roic"])
    metric = result["metrics"][0]
    assert metric["status"] == "available"
    assert metric["periods"] == 1
    assert len(metric["series"]) == 1


def test_annual_dedup_preserves_segment_and_prefers_the_app_fact(db):
    company = _company(db)
    segment = Document(company_id=company.id, title="European segment", source_type="SEC", metadata_={"segment": "Europe"})
    db.add(segment)
    db.flush()
    consolidated = _fact(db, company, period="2024-12-31:FY", fiscal_year=2024, value=100)
    consolidated.source_type = "SEC"
    vendor = _fact(db, company, period="FY2024", fiscal_year=2024, value=1000)
    vendor.source_type = "FMP"
    regional = _fact(db, company, period="2024-12-31:FY", fiscal_year=2024, value=40)
    regional.source_id = segment.id
    regional.source_type = "SEC"
    _calculated(db, company, metric="revenue", period="2024", fiscal_year=2024, value=5000)
    db.commit()
    result = FinancialTerminalService().build(db, company, metrics=["revenue"], periodicity="annual")
    metric = result["metrics"][0]
    assert metric["periods"] == 2
    assert {row["segment"]: row["value"] for row in metric["series"]} == {"consolidated": 100, "Europe": 40}
    assert all("_precedence" not in row for row in metric["series"])


def test_endpoint_eps_aliases_share_series_and_adjust_only_pre_split_basis(db):
    from app.api.routes.companies import financial_terminal

    company = _company(db)
    old = _fact(db, company, metric="eps_diluted", period="2022-12-31:FY", fiscal_year=2022, value=8)
    old.unit = "USD/share"
    old.filed = date(2023, 2, 1)
    restated = _fact(db, company, metric="eps_diluted", period="2023-12-31:FY", fiscal_year=2023, value=3)
    restated.unit = "USD/share"
    restated.filed = date(2024, 3, 1)
    shares = _fact(db, company, metric="shares_diluted", period="2022-12-31:FY", fiscal_year=2022, value=100)
    shares.unit = "shares"
    shares.filed = date(2023, 2, 1)
    db.add(CorporateAction(company_id=company.id, action_type="split", effective_date=date(2024, 2, 15), ratio=4))
    db.add(CorporateAction(company_id=company.id, action_type="split", effective_date=date(2099, 1, 1), ratio=5))
    db.commit()
    out = financial_terminal("AAA", metrics="eps_diluted,eps,shares_diluted", years=10, periodicity="annual", db=db)
    diluted, eps, shares = out["metrics"]
    assert [diluted["metric"], eps["metric"]] == ["eps_diluted", "eps"]
    assert diluted["series"] == eps["series"]
    assert [(row["value"], row["unit"], row["adjusted"]) for row in eps["series"]] == [(2, "USD/share", True), (3, "USD/share", False)]
    assert [(row["value"], row["unit"], row["adjusted"]) for row in shares["series"]] == [(400, "shares", True)]
    assert out["coverage"]["missing"] == []


@pytest.mark.parametrize("case", ["valid", "ifrs", "concept_changed", "missing_close", "undated", "vendor", "adjusted", "ambiguous_issuer", "segment"])
def test_assets_comparison_marker_only_for_a_verified_consolidated_us_gaap_close(db, case):
    company = _company(db)
    company.cik = "1234"
    document = Document(
        company_id=company.id, title="Synthetic SEC source", source_type="SEC",
        source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&ticker={'OTHER' if case == 'ambiguous_issuer' else company.ticker}&type=10-K",
        metadata_={"provider": "SEC", "segment": "Europe" if case == "segment" else None,
                   "xbrl_taxonomy": "ifrs-full" if case == "ifrs" else "us-gaap",
                   "xbrl_concept_by_metric_period": {"total_assets": {
                       "2023-12-31" if case == "missing_close" else "2024-12-31":
                           "AssetsCurrent" if case == "concept_changed" else "Assets"}}},
    )
    db.add(document)
    db.flush()
    db.add(FinancialFact(
        company_id=company.id, metric="total_assets", unit="USD", value=Decimal("450000"),
        fiscal_year=2024, fiscal_quarter="FY", period="2024-12-31:FY", source_id=document.id,
        source_type="FMP" if case == "vendor" else "SEC", is_reported=True, is_adjusted=case == "adjusted",
        accession_number="0000001234-25-000001", filed=None if case == "undated" else date(2025, 3, 1),
    ))
    db.commit()
    row = FinancialTerminalService().build(db, company, metrics=["total_assets"])["metrics"][0]["series"][0]
    assert row["value"] == Decimal("450000")
    assert row.get("comparison_basis") == ("sec-us-gaap-assets" if case == "valid" else None)


@pytest.mark.parametrize("case", [
    "date_and_unit", "same_date_conflicting_unit", "same_date_and_unit_restatement",
    "undocumented_older_value", "conflicting_same_accession", "same_accession_alias",
    "display_winner_not_latest_filing", "same_value_duplicate",
])
def test_assets_comparison_withholds_marker_before_historical_dedupe(db, case):
    """Optional Node 22+ hook runs the real TS helper on this exact SQL payload."""
    import json
    import os
    import subprocess
    from pathlib import Path

    company = _company(db)
    company.cik = "1234"
    document = Document(
        company_id=company.id, title="Synthetic annual SEC source", source_type="SEC",
        source_url="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&ticker=AAA&type=10-K",
        metadata_={"provider": "SEC", "xbrl_taxonomy": "us-gaap", "xbrl_concept_by_metric_period": {
            "total_assets": {**{f"{year}-12-31": "Assets" for year in range(2021, 2025)}, "2023-11-30": "Assets"},
        }},
    )
    db.add(document)
    db.flush()
    for year in range(2021, 2025):
        db.add(FinancialFact(
            company_id=company.id, metric="total_assets", unit="USD", value=Decimal((year - 2020) * 100),
            fiscal_year=year, fiscal_quarter="FY", period=f"{year}-12-31:FY", source_id=document.id,
            source_type="SEC", is_reported=True, accession_number=f"0000001234-{str(year + 1)[-2:]}-000001",
            filed=date(year + 1, 3, 1), created_at=datetime(2025, 3, 2, tzinfo=UTC),
        ))
    restated = case == "same_date_and_unit_restatement"
    identical = case == "same_value_duplicate"
    accepted = restated or identical
    different_basis = case in {"date_and_unit", "same_date_conflicting_unit"}
    db.add(FinancialFact(
        company_id=company.id, metric="total_assets", unit="EUR" if different_basis else "USD",
        value=Decimal("300" if identical else "350"),
        fiscal_year=2023, fiscal_quarter="FY", period="2023-11-30:FY" if case == "date_and_unit" else "2023-12-31:FY",
        source_id=None if case == "undocumented_older_value" else document.id, source_type="SEC", is_reported=True,
        accession_number={
            "conflicting_same_accession": "0000001234-24-000001",
            "same_accession_alias": "000000123424000001",
        }.get(case, "0000001234-25-000002"),
        filed=date(2025, 3, 3), created_at=datetime(2025, 3, 4 if restated else 1, tzinfo=UTC),
    ))
    db.commit()
    rows = FinancialTerminalService().build(db, company, metrics=["total_assets"])["metrics"][0]["series"]
    # The existing display winner (the most recent read) and row count are unchanged.
    assert len(rows) == 4
    target = next(row for row in rows if row["fiscal_year"] == 2023)
    assert target["value"] == Decimal("350" if restated else "300")
    assert target["unit"] == "USD"
    assert target.get("comparison_basis") == ("sec-us-gaap-assets" if accepted else None)
    assert sum("comparison_basis" in row for row in rows) == (4 if accepted else 3)

    if node := os.environ.get("GERARAI_TEST_TERMINAL_NODE"):
        helper = Path(__file__).resolve().parents[2] / "lib/research/terminal-summary.ts"
        output = subprocess.run(
            [node, "--experimental-strip-types", "--input-type=module", "-e", """
                import { readFileSync } from 'node:fs';
                import { pathToFileURL } from 'node:url';
                const { precedingThreeAnnualCloses } = await import(pathToFileURL(process.argv[1]));
                const payload = JSON.parse(readFileSync(0, 'utf8'));
                process.stdout.write(JSON.stringify(precedingThreeAnnualCloses(payload)));
            """, str(helper)],
            input=json.dumps(rows, default=str), text=True, capture_output=True, check=True, timeout=10,
        )
        assert json.loads(output.stdout) == (
            {"unit": "USD", "value": 400, "year": 2024, "from": 2021, "to": 2023,
             "mean": pytest.approx((100 + 200 + (350 if restated else 300)) / 3)} if accepted else None
        )


def test_points_carry_publication_and_computation_dates(db):
    """Frescura por cifra: el hecho lleva su fecha de publicacion (filed),
    nunca la de ingesta; la metrica calculada fecha su calculo y no finge
    una publicacion. Sin filed conocido, published_at es None."""
    company = _company(db)
    dated = _fact(db, company, period="FY2025", fiscal_year=2025, value=100,
                  when=datetime(2026, 6, 1, tzinfo=UTC))
    dated.filed = date(2026, 2, 12)
    undated = _fact(db, company, period="FY2024", fiscal_year=2024, value=90)
    calculated = _calculated(db, company, period="FY2025", fiscal_year=2025, value="0.2")
    db.commit()
    result = FinancialTerminalService().build(db, company, metrics=["revenue", "roic"])
    revenue = {row["period"]: row for row in result["metrics"][0]["series"]}
    assert revenue["FY2025"]["published_at"] == "2026-02-12"
    assert revenue["FY2025"]["computed_at"] is None
    assert revenue["FY2024"]["published_at"] is None
    roic = result["metrics"][1]["series"][0]
    assert roic["published_at"] is None
    assert roic["computed_at"] == calculated.created_at.isoformat()
