"""ThesisEvidenceService contract tests.

Thesis evidence is the raw material of professional theses: SEC annual
facts must prefer 10-K over 10-Q, market data must land dated and
sourced, and refresh passes must never duplicate rows or cross tenant
boundaries.
"""

import json
import socket
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    Document,
    FinancialFact,
    MarketPrice,
)
from app.services.canonical_close import close_basis
from app.services.thesis_evidence_service import ThesisEvidenceService, _facts_monetary_currency


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, *, name: str = "") -> Company:
    company = Company(
        ticker="AAPL", name=name, exchange="", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _gaap(entries_by_tag: dict[str, list[dict]]) -> dict:
    return {tag: {"units": {"USD": entries}} for tag, entries in entries_by_tag.items()}


# -- SEC annual extraction ----------------------------------------------------

def test_extract_latest_annual_prefers_10k_over_newer_10q():
    us_gaap = _gaap(
        {
            "Revenues": [
                {"form": "10-K", "val": 100, "start": "2024-09-28", "end": "2025-09-27", "filed": "2025-11-01"},
                {"form": "10-Q", "val": 30, "end": "2026-06-27", "filed": "2026-08-01"},
            ]
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["value"] == 100
    assert out["revenue"]["period"] == "2025-09-27:FY"
    assert out["revenue"]["fiscal_year"] == 2025
    assert out["revenue"]["fiscal_quarter"] == "FY"
    assert out["revenue"]["concept"] == "Revenues"


def test_extract_latest_annual_falls_back_to_latest_quarter():
    us_gaap = _gaap(
        {
            "Assets": [
                {"form": "10-Q", "val": 10, "end": "2026-03-28", "filed": "2026-05-01"},
                {"form": "10-Q", "val": 12, "end": "2026-06-27", "filed": "2026-08-01"},
            ]
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["total_assets"]["value"] == 12
    assert out["total_assets"]["period"] == "2026-06-27:10-Q"
    assert out["total_assets"]["fiscal_quarter"] is None


def test_extract_latest_annual_first_tag_wins_never_sums():
    us_gaap = _gaap(
        {
            "Revenues": [{"form": "10-K", "val": 100, "end": "2025-09-27", "filed": "2025-11-01"}],
            "SalesRevenueNet": [{"form": "10-K", "val": 90, "end": "2025-09-27", "filed": "2025-11-01"}],
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["value"] == 100
    assert out["revenue"]["concept"] == "Revenues"


def test_extract_latest_annual_prefers_current_tag_over_stale_preferred_tag():
    """F133 (MSFT tenant 5): "Revenues" dejo de informarse tras FY2010 y
    el extractor lo elegia por preferencia, dejando FY2010 como "Latest
    Results" aunque RevenueFromContract... tenia FY2026."""
    us_gaap = _gaap(
        {
            "Revenues": [
                {
                    "form": "10-K",
                    "val": 62484000000,
                    "start": "2009-07-01",
                    "end": "2010-06-30",
                    "filed": "2010-07-30",
                },
            ],
            "RevenueFromContractWithCustomerExcludingAssessedTax": [
                {
                    "form": "10-K",
                    "val": 331839000000,
                    "start": "2025-07-01",
                    "end": "2026-06-30",
                    "filed": "2026-07-29",
                },
            ],
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["value"] == 331839000000
    assert out["revenue"]["concept"] == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert out["revenue"]["period"] == "2026-06-30:FY"


def test_extract_latest_annual_excludes_quarter_republished_in_10k():
    """F133: el 10-K republica trimestres; un Q4 (start 2010-04-01,
    16.039B - el valor exacto que prod guardo como "FY2010") no es un
    dato anual aunque venga con form 10-K."""
    us_gaap = _gaap(
        {
            "Revenues": [
                {
                    "form": "10-K",
                    "val": 62484000000,
                    "start": "2009-07-01",
                    "end": "2010-06-30",
                    "filed": "2010-07-30",
                },
                {
                    "form": "10-K",
                    "val": 16039000000,
                    "start": "2010-04-01",
                    "end": "2010-06-30",
                    "filed": "2010-07-30",
                },
            ]
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["value"] == 62484000000
    assert out["revenue"]["fiscal_year"] == 2010


def test_extract_latest_annual_q4_only_in_10k_is_not_labeled_fy():
    """Auditor F133: si el tag SOLO tiene un Q4 republicado en 10-K, el
    fallback no puede volver a etiquetarlo FY."""
    us_gaap = _gaap(
        {
            "Revenues": [
                {
                    "form": "10-K",
                    "val": 16039000000,
                    "start": "2010-04-01",
                    "end": "2010-06-30",
                    "filed": "2010-07-30",
                },
            ]
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["period"] == "2010-06-30:10-K"
    assert out["revenue"]["fiscal_quarter"] is None


def test_extract_latest_annual_annual_beats_newer_quarter_across_tags():
    """Auditor F133: un anual valido en un tag gana a un trimestre mas
    reciente de otro tag."""
    us_gaap = _gaap(
        {
            "Revenues": [
                {
                    "form": "10-K",
                    "val": 245122000000,
                    "start": "2023-07-01",
                    "end": "2024-06-30",
                    "filed": "2024-07-30",
                },
            ],
            "RevenueFromContractWithCustomerExcludingAssessedTax": [
                {
                    "form": "10-Q",
                    "val": 90000000000,
                    "start": "2026-04-01",
                    "end": "2026-06-30",
                    "filed": "2026-07-29",
                },
            ],
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["value"] == 245122000000
    assert out["revenue"]["concept"] == "Revenues"
    assert out["revenue"]["period"] == "2024-06-30:FY"


def test_extract_latest_annual_amendment_does_not_displace_newer_period():
    """Auditor F133: una enmienda (filed reciente) de un periodo antiguo
    no desplaza al periodo mas reciente: se elige por periodo cubierto."""
    us_gaap = _gaap(
        {
            "Revenues": [
                {
                    "form": "10-K",
                    "val": 100,
                    "start": "2023-01-01",
                    "end": "2023-12-31",
                    "filed": "2026-03-01",
                },
                {
                    "form": "10-K",
                    "val": 200,
                    "start": "2025-01-01",
                    "end": "2025-12-31",
                    "filed": "2026-02-01",
                },
            ]
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["value"] == 200
    assert out["revenue"]["period"] == "2025-12-31:FY"


def test_extract_latest_annual_flow_without_start_is_not_annual():
    """Auditor F133: una metrica de flujo sin start no puede probar
    duracion anual; una instantanea sin start si."""
    us_gaap = _gaap(
        {
            "Revenues": [
                {"form": "10-K", "val": 100, "end": "2025-12-31", "filed": "2026-02-01"},
            ],
            "Assets": [
                {"form": "10-K", "val": 500, "end": "2025-12-31", "filed": "2026-02-01"},
            ],
        }
    )
    out = ThesisEvidenceService()._extract_latest_annual(us_gaap)
    assert out["revenue"]["period"] == "2025-12-31:10-K"
    assert out["revenue"]["fiscal_quarter"] is None
    assert out["total_assets"]["period"] == "2025-12-31:FY"
    assert out["total_assets"]["fiscal_quarter"] == "FY"


def test_extract_latest_annual_skips_entries_without_value_or_end():
    us_gaap = _gaap(
        {
            "NetIncomeLoss": [
                {"form": "10-K", "val": None, "end": "2025-09-27", "filed": "2025-11-01"},
                {"form": "10-K", "val": 42, "filed": "2025-11-01"},
            ]
        }
    )
    assert ThesisEvidenceService()._extract_latest_annual(us_gaap) == {}


# -- Finnhub market ingest -----------------------------------------------------

def _stub_market(service, quote=None, profile=None, quote_exc=None):
    if quote_exc is not None:
        service._fetch_quote = lambda ticker: (_ for _ in ()).throw(quote_exc)
    else:
        service._fetch_quote = lambda ticker: quote
    service._fetch_profile = lambda ticker: profile


def test_ingest_market_persists_dated_sourced_price_and_market_cap(db):
    company = _company(db, name="AAPL")
    service = ThesisEvidenceService()
    friday = datetime(2026, 9, 25, 20, 0, tzinfo=UTC)  # viernes de mercado
    _stub_market(
        service,
        quote={"c": 190.5, "t": int(friday.timestamp()), "v": 12345},
        profile={"name": "Apple Inc.", "marketCapitalization": 2900.0, "exchange": "NASDAQ"},
    )
    result = service._ingest_market(db, company)
    db.commit()

    assert result["status"] == "ok"
    assert result["price"] == 190.5
    assert result["price_as_of"] == "2026-09-25"
    # La barra se fecha con el timestamp del proveedor, no con el dia de la
    # ingesta: una ingesta de domingo escribe la barra del viernes.
    price_row = db.scalar(
        select(MarketPrice).where(
            MarketPrice.company_id == company.id, MarketPrice.date == friday.date()
        )
    )
    assert price_row is not None
    assert price_row.close == Decimal("190.5")
    assert price_row.volume == 12345
    # Spot no es barra ajustada: la fila nueva no afirma ajuste.
    assert price_row.adj_close is None
    assert price_row.source == "Finnhub"
    assert db.scalar(
        select(func.count()).select_from(MarketPrice).where(
            MarketPrice.company_id == company.id
        )
    ) == 1

    cap = db.scalar(
        select(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap",
        )
    )
    assert cap is not None
    # Finnhub reports millions of USD; the fact stores full USD.
    assert cap.value == Decimal("2900000000")
    assert cap.source_type == "Finnhub"
    assert cap.confidence == Decimal("0.75")
    # Fechado con la sesion del proveedor (viernes), no con el dia de ingesta.
    assert cap.period == "2026-09-25"

    # Placeholder name (== ticker) and empty exchange get filled from profile.
    assert company.name == "Apple Inc."
    assert company.exchange == "NASDAQ"


def test_ingest_market_without_quote_keeps_honest_pending_state(db):
    company = _company(db)
    service = ThesisEvidenceService()
    _stub_market(service, quote_exc=RuntimeError("no key"), profile=None)
    result = service._ingest_market(db, company)
    db.commit()

    assert result["status"] == "pending"
    assert "detail" in result
    assert db.scalar(
        select(func.count())
        .select_from(MarketPrice)
        .where(MarketPrice.company_id == company.id)
    ) == 0


def test_ingest_market_is_idempotent_within_a_day(db):
    company = _company(db)
    service = ThesisEvidenceService()
    friday = int(datetime(2026, 9, 25, 20, 0, tzinfo=UTC).timestamp())
    _stub_market(
        service,
        quote={"c": 190.5, "t": friday},
        profile={"name": "Apple Inc.", "marketCapitalization": 2900.0, "exchange": "NASDAQ"},
    )
    service._ingest_market(db, company)
    _stub_market(service, quote={"c": 191.0, "t": friday}, profile={"marketCapitalization": 2900.0})
    service._ingest_market(db, company)
    db.commit()

    rows = db.scalars(
        select(MarketPrice).where(MarketPrice.company_id == company.id)
    ).all()
    assert len(rows) == 1
    assert rows[0].close == Decimal("191.0")
    assert rows[0].date == datetime(2026, 9, 25, 20, 0, tzinfo=UTC).date()
    assert rows[0].close == Decimal("191.0")
    assert db.scalar(
        select(func.count())
        .select_from(FinancialFact)
        .where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap",
        )
    ) == 1


# -- document dedupe + tenant-scoped fact replacement --------------------------

def test_get_or_create_document_is_idempotent(db):
    company = _company(db)
    service = ThesisEvidenceService()
    first = service._get_or_create_document(
        db, company, title="10-K 2025", source_type="SEC", source_url="https://sec.gov/x"
    )
    second = service._get_or_create_document(
        db, company, title="10-K 2025", source_type="SEC", source_url="https://sec.gov/x"
    )
    db.commit()
    assert first.id == second.id
    assert second.metadata_["auto_ingested"] is True
    assert db.scalar(
        select(func.count()).select_from(Document).where(Document.company_id == company.id)
    ) == 1


def test_replace_facts_scoped_to_source_type_and_tenant(db):
    company = _company(db)
    today = datetime.now(UTC).date().isoformat()

    def _fact(metric, source_type, tenant_id):
        return FinancialFact(
            company_id=company.id, metric=metric, value=Decimal("1"), unit="USD",
            period=today, source_type=source_type, is_reported=True,
            confidence=Decimal("0.5"), tenant_id=tenant_id,
        )

    db.add(_fact("revenue", "SEC", "tenant-test"))
    db.add(_fact("assets", "Finnhub", "tenant-test"))
    db.flush()

    # Cross-tenant rows cannot be written from a tenant-scoped session
    # (the before_flush hook forbids it), so seed the other tenant's fact
    # through a separate tenant-less session, as a different tenant's own
    # connection would.
    engine = db.get_bind()
    with Session(engine) as other_db:
        other_db.add(_fact("revenue", "SEC", "other-tenant"))
        other_db.commit()

    ThesisEvidenceService()._replace_facts(db, company, "SEC")
    db.commit()

    remaining = db.scalars(
        select(FinancialFact).where(FinancialFact.company_id == company.id)
    ).all()
    assert {(f.metric, f.source_type) for f in remaining} == {("assets", "Finnhub")}

    with Session(engine) as verify_db:
        survivor = verify_db.scalar(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.source_type == "SEC",
            )
        )
    assert survivor is not None
    assert survivor.tenant_id == "other-tenant"


def test_ingest_fundamentals_preserva_historico_sec(db, monkeypatch):
    """El ingest de evidencia NO debe borrar el historico SEC de refresh/sec:
    solo rellena el ultimo anual cuando falta (bug: borraba todo y dejaba
    1 ano por metrica, rompiendo el DCF tras cada tesis)."""
    company = _company(db)
    for year in (2023, 2024, 2025):
        db.add(
            FinancialFact(
                company_id=company.id, metric="revenue",
                value=Decimal(str(year)), unit="USD",
                period=f"{year}-12-31:FY", fiscal_year=year,
                source_type="SEC", is_reported=True, confidence=Decimal("0.95"),
            )
        )
    db.commit()

    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda cik: {
        "facts": {"us-gaap": _gaap({
            "Revenues": [
                {"form": "10-K", "val": 999, "start": "2025-01-01", "end": "2025-12-31", "fy": "2025", "fp": "FY", "filed": "2026-02-01"},
            ],
        })},
    })

    result = service._ingest_fundamentals(db, company, "0000320193")
    assert result["status"] == "ok"

    periods = {
        f.period
        for f in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.source_type == "SEC",
                FinancialFact.metric == "revenue",
            )
        )
    }
    assert periods == {"2023-12-31:FY", "2024-12-31:FY", "2025-12-31:FY"}


@pytest.mark.parametrize("ticker, concept, value, currency, filing_date, accession", [
    ("GFL", "RevenueFromContractsWithCustomers", 6_615_900_000, "CAD", date(2026, 2, 18), "0001104659-26-016748"),
    ("BN", "ProfitLossAttributableToOwnersOfParent", 1_307_000_000, "USD", date(2026, 3, 18), "0001001085-26-000006"),
])
def test_thesis_sec_40f_preserves_observed_annual_financial_facts(db, monkeypatch, ticker, concept, value, currency, filing_date, accession):
    def no_network(*args, **kwargs):
        pytest.fail("SEC snapshot control attempted network traffic")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)
    bundle = json.loads((Path(__file__).parent / "fixtures/sec_coverage/us_19_20261111.json").read_text())
    payload = bundle["snapshots"][ticker]
    cik = str(payload["cik"]).zfill(10)
    assert payload["facts"]["ifrs-full"][concept]["units"][currency][0]["val"] == value
    company = Company(ticker=ticker, name=payload["entityName"], exchange="NYSE", currency=currency,
                      cik=cik, company_type="research_candidate", valuation_model="unassigned")
    db.add(company)
    db.flush()
    legacy = None
    if ticker == "BN":
        legacy = FinancialFact(company_id=company.id, metric="net_income", value=Decimal(value),
                               period="2025-12-31:40-F", fiscal_year=2025, unit="USD",
                               source_type="SEC", is_reported=True)
        db.add(legacy)
        db.flush()
    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda requested: payload if requested == cik else pytest.fail(requested))
    result = service._ingest_fundamentals(db, company, cik)
    assert result["status"] == "ok" and result["identity_verified"] is True
    metric = "revenue" if ticker == "GFL" else "net_income"
    row = db.scalar(select(FinancialFact).where(FinancialFact.company_id == company.id,
                                               FinancialFact.metric == metric, FinancialFact.period == "2025-12-31:FY"))
    assert row is not None
    assert (row.value, row.unit, row.period, row.fiscal_quarter) == (value, currency, "2025-12-31:FY", "FY")
    assert (row.filed, row.accession_number, row.is_reported) == (filing_date, accession, True)
    assert row.source.source_url == f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    assert service._ingest_fundamentals(db, company, cik)["facts_imported"] == 0
    persisted = list(db.scalars(select(FinancialFact).where(FinancialFact.company_id == company.id)))
    if ticker == "BN":
        assert legacy in persisted and legacy.filed is None and legacy.accession_number is None
        assert [f.period for f in persisted if f.metric == "net_income"].count("2025-12-31:FY") == 1
        assert {f.period for f in persisted if f.metric in {"capital_expenditure", "shares_diluted"}} == {"2025-12-31:40-F"}
    else:
        assert {f.metric for f in persisted} == {"revenue", "net_income"}

    if metric == "revenue":
        from app.valuation.financial_snapshot import FinancialSnapshotBuilder

        build = FinancialSnapshotBuilder().build
        before_filing = build(db, company, as_of=filing_date - timedelta(days=1))
        assert before_filing.value(metric) is None
        on_filing = build(db, company, as_of=filing_date)
        assert on_filing.value(metric) == value
        assert on_filing.fact_ids()[metric] == row.id


@pytest.mark.parametrize("mode", ["partial", "missing-accession", "bad-filing-date", "no-annual", "ambiguous"])
def test_thesis_sec_incidental_us_gaap_never_opens_a_generic_ifrs_fallback(db, monkeypatch, mode):
    payload = json.loads((Path(__file__).parent / "fixtures/sec_coverage/us_19_20261111.json").read_text())["snapshots"]["GFL"]
    tags = payload["facts"]["ifrs-full"]
    keys = ("RevenueFromContractsWithCustomers", "ProfitLossAttributableToOwnersOfParent")
    annual = tags[keys[0]]["units"]["CAD"][0]
    unknown_instant = {k: v for k, v in annual.items() if k != "start"}
    tags["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"] = {"units": {"CAD": [unknown_instant]}}
    tags["AdjustedWeightedAverageShares"] = {"units": {"shares": [unknown_instant]}}
    tags["NumberOfSharesOutstanding"] = {"units": {"shares": [unknown_instant]}}
    income = tags[keys[1]]["units"]["CAD"][0]
    if mode == "partial":
        income["start"] = "2025-10-01"
    elif mode == "missing-accession":
        income.pop("accn")
    elif mode == "bad-filing-date":
        income["filed"] = "2025-10-01"
    elif mode == "no-annual":
        income["start"] = annual["start"] = "2025-10-01"
    else:
        tags[keys[1]]["units"] = {"USD": [income]}
    company = Company(ticker="GFL", name=payload["entityName"], exchange="NYSE", currency="CAD",
                      cik="0001780232", company_type="research_candidate", valuation_model="unassigned")
    db.add(company)
    db.flush()
    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda cik: payload)
    result = service._ingest_fundamentals(db, company, "0001780232")
    rows = list(db.scalars(select(FinancialFact).where(FinancialFact.company_id == company.id)))
    if mode in {"ambiguous", "no-annual"}:
        assert result["status"] == "pending"
        assert ("más de una divisa" if mode == "ambiguous" else "Sin flujos anuales 40-F") in result["detail"]
        assert rows == []
        assert db.scalar(select(Document.id).where(Document.company_id == company.id)) is None
    else:
        assert result["status"] == "ok"
        assert [(f.metric, f.period, f.unit) for f in rows] == [("revenue", "2025-12-31:FY", "CAD")]
        assert service._ingest_fundamentals(db, company, "0001780232")["facts_imported"] == 0


@pytest.mark.parametrize("has_current_fact", [False, True])
def test_thesis_sec_40f_uses_one_local_filing_cutoff(db, monkeypatch, has_current_fact):
    from app.core import local_date
    from app.valuation.financial_snapshot import FinancialSnapshotBuilder

    # 23:30 UTC on Feb 17 is already Feb 18 in the product's effective date.
    clock_reads = []

    def now():
        clock_reads.append(1)
        return datetime(2026, 2, 17, 23, 30, tzinfo=UTC)

    monkeypatch.setattr(local_date, "_utc_now", now)
    payload = json.loads((Path(__file__).parent / "fixtures/sec_coverage/us_19_20261111.json").read_text())["snapshots"]["GFL"]
    tags = payload["facts"]["ifrs-full"]
    revenue = tags["RevenueFromContractsWithCustomers"]["units"]["CAD"][0]
    benefit = tags["ProfitLossAttributableToOwnersOfParent"]["units"]["CAD"][0]
    tomorrow_revenue = {**revenue, "filed": "2026-02-19", "val": 8_888_888_888}
    tags["RevenueFromContractsWithCustomers"]["units"] = {"CAD": [tomorrow_revenue]}
    if has_current_fact:
        tags["RevenueFromContractsWithCustomers"]["units"]["CAD"].append(revenue)
        # Tomorrow's competing currency is also ineligible, not an ambiguity with CAD today.
        tags["ProfitLossAttributableToOwnersOfParent"]["units"] = {"USD": [{**benefit, "filed": "2026-02-19"}]}
    else:
        tags.pop("ProfitLossAttributableToOwnersOfParent")
    company = Company(ticker="GFL", name=payload["entityName"], exchange="NYSE", currency="CAD",
                      cik="0001780232", company_type="research_candidate", valuation_model="unassigned")
    db.add(company)
    db.flush()
    service = ThesisEvidenceService()
    monkeypatch.setattr(service, "_fetch_company_facts", lambda cik: payload)
    result = service._ingest_fundamentals(db, company, "0001780232")
    ingest_clock_reads = list(clock_reads)
    rows = list(db.scalars(select(FinancialFact).where(FinancialFact.company_id == company.id)))
    if not has_current_fact:
        assert result["status"] == "pending" and "Sin flujos anuales 40-F" in result["detail"]
        assert rows == []
        assert db.scalar(select(Document.id).where(Document.company_id == company.id)) is None
        assert FinancialSnapshotBuilder().build(db, company).value("revenue") is None
    else:
        assert result["status"] == "ok"
        assert [(f.metric, f.value, f.unit, f.filed) for f in rows] == [("revenue", revenue["val"], "CAD", date(2026, 2, 18))]
        assert FinancialSnapshotBuilder().build(db, company).value("revenue") == revenue["val"]
    assert ingest_clock_reads == [1]


def test_thesis_sec_does_not_mix_financial_us_gaap_and_ifrs(db, monkeypatch):
    company = _company(db)
    service = ThesisEvidenceService()
    annual = {"form": "10-K", "start": "2025-01-01", "end": "2025-12-31", "val": 100}
    payload = {"facts": {"us-gaap": _gaap({"Revenues": [annual]}), "ifrs-full": {
        "ProfitLoss": {"units": {"CAD": [{**annual, "form": "40-F", "val": 20}]}},
    }}}
    monkeypatch.setattr(service, "_fetch_company_facts", lambda cik: payload)
    result = service._ingest_fundamentals(db, company, "0000320193")
    assert result["status"] == "ok" and result["metrics"] == ["revenue"]
    facts = list(db.scalars(select(FinancialFact).where(FinancialFact.company_id == company.id)))
    assert [(f.metric, f.value, f.unit) for f in facts] == [("revenue", 100, "USD")]


def test_thesis_sec_40f_still_requires_annual_duration_for_flows():
    part_year = {"form": "40-F", "start": "2025-10-01", "end": "2025-12-31", "val": 100}
    result = ThesisEvidenceService()._extract_recent_annuals(_gaap({"Revenues": [part_year]}))
    assert result["revenue"][0]["period"] == "2025-12-31:40-F"
    assert result["revenue"][0]["fiscal_quarter"] is None


def test_ingest_market_quote_sin_timestamp_no_fabrica_barra(db):
    """Sin timestamp del proveedor no hay fecha honesta: no se escribe nada.

    Adversarial: con el codigo viejo la quote se fechaba con el dia de la
    ingesta y aparecia una barra de hoy (domingo si hoy es domingo).
    """
    company = _company(db)
    service = ThesisEvidenceService()
    _stub_market(service, quote={"c": 190.5}, profile={"marketCapitalization": 2900.0})
    result = service._ingest_market(db, company)
    db.commit()

    assert result["status"] == "pending"
    assert "timestamp" in result["detail"]
    assert db.scalar(
        select(func.count()).select_from(MarketPrice).where(
            MarketPrice.company_id == company.id
        )
    ) == 0


def test_ingest_market_quote_fecha_futura_rechazada(db):
    company = _company(db)
    service = ThesisEvidenceService()
    future = datetime.now(UTC).timestamp() + 3 * 86400
    _stub_market(service, quote={"c": 190.5, "t": int(future)}, profile=None)
    result = service._ingest_market(db, company)
    db.commit()

    assert result["status"] == "pending"
    assert "futura" in result["detail"]
    assert db.scalar(
        select(func.count()).select_from(MarketPrice).where(
            MarketPrice.company_id == company.id
        )
    ) == 0


def test_ingest_market_quote_sin_volumen_deja_null_no_cero(db):
    friday = int(datetime(2026, 9, 25, 20, 0, tzinfo=UTC).timestamp())
    company = _company(db)
    service = ThesisEvidenceService()
    _stub_market(service, quote={"c": 190.5, "t": friday}, profile=None)
    service._ingest_market(db, company)
    db.commit()

    row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
    assert row is not None
    assert row.volume is None


def test_ingest_market_spot_does_not_change_legacy_adjusted_bar(db):
    """La fuente legacy no es canónica: conservar la barra sin mezclarla."""
    friday = datetime(2026, 9, 25, 20, 0, tzinfo=UTC)
    company = _company(db)
    db.add(
        MarketPrice(
            company_id=company.id,
            date=friday.date(),
            open=Decimal("185.0"),
            high=Decimal("191.0"),
            low=Decimal("184.0"),
            close=Decimal("189.0"),
            adj_close=Decimal("181.75"),
            volume=50000,
            source="Finnhub",
        )
    )
    db.flush()
    service = ThesisEvidenceService()
    _stub_market(
        service,
        quote={"c": 190.5, "t": int(friday.timestamp())},
        profile=None,
    )
    result = service._ingest_market(db, company)
    db.commit()

    rows = db.scalars(select(MarketPrice).where(MarketPrice.company_id == company.id)).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.close == Decimal("189.0")
    assert result["status"] == "ok" and result["price"] == 190.5
    assert row.adj_close == Decimal("181.75")
    assert row.open == Decimal("185.0")
    assert row.high == Decimal("191.0")
    assert row.low == Decimal("184.0")
    assert row.volume == 50000


def test_ingest_market_quote_malformada_no_propaga_excepcion(db):
    company = _company(db)
    service = ThesisEvidenceService()
    _stub_market(service, quote={"c": 190.5, "t": "no-es-un-numero"}, profile=None)
    result = service._ingest_market(db, company)
    db.commit()

    assert result["status"] == "pending"
    assert "timestamp" in result["detail"]
    assert db.scalar(
        select(func.count()).select_from(MarketPrice).where(
            MarketPrice.company_id == company.id
        )
    ) == 0


def test_collect_earnings_error_no_expone_detalle_interno(db):
    company = _company(db)
    service = ThesisEvidenceService()

    def boom():
        raise RuntimeError("Task <Task pending name='x' coro=<_fetch_day_pooled() at earnings_calendar.py:198>>")

    service._fetch_earnings = boom
    result = service._collect_earnings(db, company)
    text = str(result)
    assert "Calendario de resultados inaccesible ahora mismo." in text
    assert "RuntimeError" not in text
    assert "_fetch_day_pooled" not in text
    assert "earnings_calendar.py" not in text


def test_ingest_market_sin_timestamp_no_escribe_market_cap(db):
    company = _company(db)
    service = ThesisEvidenceService()
    _stub_market(service, quote={"c": 190.5}, profile={"marketCapitalization": 2900.0})
    service._ingest_market(db, company)
    db.commit()

    assert db.scalar(
        select(func.count()).select_from(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap",
        )
    ) == 0


@pytest.mark.parametrize("adjusted", [None, Decimal("4200")])
def test_market_rejected_unitless_spot_does_not_publish_ok(db, adjusted):
    company = _company(db)
    # A US listing can still have a mismatched persisted price unit.
    # Exercise the unit gate, not the earlier non-US provider guard.
    company.exchange = "NASDAQ"
    friday = datetime(2026, 9, 25, 20, tzinfo=UTC)
    bar = MarketPrice(company_id=company.id, date=friday.date(), open=4200, high=4300, low=4150,
                      close=4255, adj_close=adjusted, quote_currency="GBX", source="yfinance")
    db.add(bar)
    db.commit()
    service = ThesisEvidenceService()
    _stub_market(service, quote={"c": 42.55, "t": int(friday.timestamp())}, profile=None)
    result = service._ingest_market(db, company)
    assert result["status"] == "unknown_price_unit"
    assert "price" not in result
    assert (bar.open, bar.high, bar.low, bar.close) == (4200, 4300, 4150, 4255)
    assert bar.quote_currency == "GBX"


def test_finnhub_usd_spot_refreshes_twice_on_same_provider_date(db):
    """Explicit USD provenance must not freeze the close after its first write."""
    company = _company(db)
    company.exchange = 'NASDAQ'
    service = ThesisEvidenceService()
    friday = datetime(2026, 9, 25, 20, tzinfo=UTC)
    for price, volume in [(190, 100), (195, 200)]:
        _stub_market(service, quote={'c': price, 't': int(friday.timestamp()), 'v': volume}, profile=None)
        result = service._ingest_market(db, company)
        db.commit()
        assert result['status'] == 'ok'
        row = db.scalar(select(MarketPrice).where(MarketPrice.company_id == company.id))
        assert row.close == Decimal(price)
        assert row.volume == volume
        assert row.quote_currency == 'USD'
        assert row.source == 'Finnhub'
        assert row.adj_close is None
    assert (row.open, row.high, row.low) == (190, 190, 190)
    assert db.scalar(select(func.count()).select_from(MarketPrice).where(MarketPrice.company_id == company.id)) == 1


@pytest.mark.parametrize("adjusted", [None, Decimal("185")])
def test_finnhub_spot_is_separate_from_official_close(db, adjusted):
    company = _company(db)
    company.exchange = 'NASDAQ'
    friday = datetime(2026, 9, 25, 20, tzinfo=UTC)
    row = MarketPrice(company_id=company.id, date=friday.date(), open=180, high=200, low=175,
                      close=190, adj_close=adjusted, volume=123, quote_currency='USD', source='yfinance')
    db.add(row)
    db.commit()
    service = ThesisEvidenceService()
    _stub_market(service, quote={'c': 195, 't': int(friday.timestamp()), 'v': 999}, profile=None)
    result = service._ingest_market(db, company)
    db.commit()
    row = db.scalars(select(MarketPrice).where(MarketPrice.company_id == company.id)).one()
    assert (row.open, row.high, row.low, row.close, row.volume) == (180, 200, 175, 190, 123)
    assert row.adj_close == adjusted
    assert row.quote_currency == 'USD' and row.source == 'yfinance'
    assert close_basis(row.source) == 'official_close'
    assert result['status'] == 'ok' and result['price'] == 195
    assert result['price_as_of'] == friday.date().isoformat()
    assert result['source'] == 'Finnhub' and result['close_basis'] == 'spot_quote'
    assert result['quote_currency'] == 'USD'


def test_non_us_listing_never_fetches_finnhub_spot_or_overwrites_gbx(db):
    company = _company(db)
    company.ticker = 'CGEO.L'
    company.currency = 'GBP'
    company.exchange = 'LSE'
    friday = datetime(2026, 9, 25, 20, tzinfo=UTC)
    row = MarketPrice(company_id=company.id, date=friday.date(), open=4200, high=4300, low=4150,
                      close=4255, adj_close=4200, quote_currency='GBX', source='yfinance')
    db.add(row)
    db.commit()
    service = ThesisEvidenceService()
    def forbidden_quote(_ticker):
        pytest.fail('Finnhub quote must not be called for a non-US listing')
    service._fetch_quote = forbidden_quote
    service._fetch_profile = lambda _ticker: None
    result = service._ingest_market(db, company)
    assert result['status'] == 'pending'
    assert 'price' not in result
    assert (row.open, row.high, row.low, row.close, row.adj_close) == (4200, 4300, 4150, 4255, 4200)
    assert row.quote_currency == 'GBX'


def test_us_gaap_path_uses_detected_reporting_currency():
    # Emisor que presenta en US GAAP pero reporta en EUR: buscar solo la
    # unidad "USD" dejaba la evidencia vacia. La divisa se detecta del payload.
    service = ThesisEvidenceService()
    us_gaap = {
        "Revenues": {"units": {"EUR": [
            {"form": "10-K", "val": 100, "start": "2024-01-01", "end": "2024-12-31", "filed": "2025-03-01"},
        ]}},
    }
    assert _facts_monetary_currency(us_gaap) == "EUR"
    out = service._extract_recent_annuals(us_gaap, currency=_facts_monetary_currency(us_gaap))
    assert out["revenue"][0]["value"] == 100
    assert out["revenue"][0]["unit"] == "EUR"
