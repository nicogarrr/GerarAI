"""Regla B paso 2 a nivel de servicio (mutantes M2 y puerta as_of).

Los unitarios llaman a las funciones directamente y NO fijan el cableado:
estos tests corren refresh_from_sec entero y fijan que
- los 3 llamadores de _merge_for_metric (anual, trimestral, YTD) pasan
  zero_notes y la metadata del documento persiste sec_total_debt_zero_notes
  por ambito (M2: quitar zero_notes_quarterly del llamador trimestral debe
  fallar aqui);
- una cifra recuperada via FMP se inserta como hecho con su fuente citada;
- la puerta as_of: la recuperacion NUNCA corre en un corte historico.
"""

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Document, FinancialFact
from app.services import financial_ingestion_service as ingestion
from app.services.financial_ingestion_service import FinancialIngestionService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker="XYZ"):
    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="USD",
        sector="S",
        industry="I",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


YEARS = ["2023-12-31", "2024-12-31", "2025-12-31"]
ACCNS = {"2023-12-31": "K23", "2024-12-31": "K24", "2025-12-31": "K25"}
FILED = {"2023-12-31": "2024-02-06", "2024-12-31": "2025-02-11", "2025-12-31": "2026-02-10"}


def _flow(concept_vals):
    out = {}
    for concept, vals in concept_vals.items():
        out[concept] = {
            "units": {
                "USD": [
                    {
                        "fy": int(end[:4]), "fp": "FY", "form": "10-K",
                        "start": _year_start(end),
                        "end": end, "val": val, "filed": FILED[end], "accn": ACCNS[end],
                    }
                    for (end, val) in zip(YEARS, vals)
                ]
            }
        }
    return out


def _year_start(end):
    year = int(end[:4])
    return f"{year - 1}-12-31"


def _instant(concept_vals):
    out = {}
    for concept, vals in concept_vals.items():
        out[concept] = {
            "units": {
                "USD": [
                    {
                        "fy": int(end[:4]), "fp": "FY", "form": "10-K",
                        "end": end, "val": val, "filed": FILED[end], "accn": ACCNS[end],
                    }
                    for (end, val) in zip(YEARS, vals)
                ]
            }
        }
    return out


def _base_payload():
    us_gaap = {}
    us_gaap.update(
        _flow(
            {
                "RevenueFromContractWithCustomerExcludingAssessedTax": [1000, 2000, 3000],
                "NetCashProvidedByUsedInOperatingActivities": [100, 200, 300],
                "PaymentsToAcquirePropertyPlantAndEquipment": [10, 20, 30],
            }
        )
    )
    us_gaap.update(
        _instant(
            {
                "CashAndCashEquivalentsAtCarryingValue": [500, 600, 700],
                "Assets": [5000, 6000, 7000],
                "Liabilities": [2000, 2500, 3000],
            }
        )
    )
    return us_gaap


class _FakeSEC:
    def __init__(self, payload):
        self._payload = payload

    async def cik_for_ticker(self, ticker, entity_name=None, exchange=None):
        return "0000000001"

    async def company_facts(self, cik):
        return {"facts": {"us-gaap": self._payload}}

    async def annual_report_anchors(self, cik):
        return {accn: end for end, accn in ACCNS.items()}


async def _no_yfinance(ticker):
    return {}


def _run(db, monkeypatch, us_gaap, *, fmp_rows=None, as_of=None, spy=None):
    monkeypatch.setattr(ingestion, "SECClient", lambda: _FakeSEC(us_gaap))
    if fmp_rows is not None:
        class _FakeFMP:
            def configured(self):
                return True

            async def balance_sheet(self, ticker, limit=10):
                return fmp_rows

        monkeypatch.setattr(ingestion, "FMPClient", lambda: _FakeFMP())
    # yfinance NUNCA se toca en tests: sin red.
    monkeypatch.setattr(ingestion, "_yfinance_total_debt_by_end", _no_yfinance)
    if spy is not None:
        monkeypatch.setattr(ingestion, "_recover_total_debt_gaps", spy)
    company = _company(db)
    asyncio.run(FinancialIngestionService().refresh_from_sec(db=db, company=company, as_of=as_of))
    return company


def _document(db, company):
    return db.scalar(select(Document).where(Document.company_id == company.id, Document.source_type == "SEC"))


def _fy_facts(db, company, metric):
    return list(
        db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric == metric,
                FinancialFact.fiscal_quarter == "FY",
            )
        )
    )


def _gap_payload():
    """0 declarado contradictorio (solo arrendamiento financiero positivo) en
    los 2 cierres mas recientes; deuda normal en el primero."""
    us_gaap = _base_payload()
    us_gaap.update(
        _instant(
            {
                "DebtLongtermAndShorttermCombinedAmount": [500, 0, 0],
                "FinanceLeaseLiability": [100, 100, 100],
            }
        )
    )
    return us_gaap


def test_fy_hueco_persiste_motivo_y_fmp_recupera_el_cierre_con_fuente(db, monkeypatch):
    us_gaap = _gap_payload()
    fmp_rows = [
        {"date": "2025-12-31", "totalDebt": 9_000_000_000, "fillingDate": "2026-02-05"}
    ]
    company = _run(db, monkeypatch, us_gaap, fmp_rows=fmp_rows)

    notes = _document(db, company).metadata_["sec_total_debt_zero_notes"]
    # Hueco sin fuente: motivo persistido, sin recovered_via.
    assert notes["FY"]["2024-12-31"]["reason"] == "declared_zero_contradicted_but_no_positive_total"
    assert "recovered_via" not in notes["FY"]["2024-12-31"]
    # Hueco cubierto por FMP: motivo + fuente citada.
    assert notes["FY"]["2025-12-31"]["reason"] == "declared_zero_contradicted_but_no_positive_total"
    assert notes["FY"]["2025-12-31"]["recovered_via"]["source"] == "fmp_balance_sheet"

    facts = {str(f.period): f for f in _fy_facts(db, company, "total_debt")}
    # Cierre sano: el agregado declarado (500) ya incluye todo; reportado.
    assert facts["2023-12-31:FY"].value == Decimal("500")
    assert facts["2023-12-31:FY"].is_reported is True
    # Hueco: SIN fila, nunca el 0.
    assert "2024-12-31:FY" not in facts
    # Recuperado via FMP: terceros -> is_reported False, confidence 0.85.
    recovered = facts["2025-12-31:FY"]
    assert recovered.value == Decimal("9000000000")
    assert recovered.is_reported is False
    assert recovered.confidence == Decimal("0.85")


def test_quarterly_zero_notes_cableado_en_el_llamador_trimestral(db, monkeypatch):
    """M2: quitar zero_notes_quarterly del llamador trimestral deja la metadata
    sin el ambito Q y este test falla."""
    us_gaap = _base_payload()
    us_gaap.update(_instant({"LongTermDebt": [500, 600, 700]}))
    us_gaap["DebtLongtermAndShorttermCombinedAmount"] = {
        "units": {
            "USD": [
                {
                    "fy": 2025, "fp": "Q1", "form": "10-Q",
                    "end": "2025-03-31", "val": 0,
                    "filed": "2025-04-25", "accn": "Q1ACC",
                }
            ]
        }
    }
    us_gaap["FinanceLeaseLiability"] = {
        "units": {
            "USD": [
                {
                    "fy": 2025, "fp": "Q1", "form": "10-Q",
                    "end": "2025-03-31", "val": 50,
                    "filed": "2025-04-25", "accn": "Q1ACC",
                }
            ]
        }
    }
    company = _run(db, monkeypatch, us_gaap)

    notes = _document(db, company).metadata_["sec_total_debt_zero_notes"]
    assert notes["Q"]["2025-03-31"]["reason"] == "declared_zero_contradicted_but_no_positive_total"
    assert notes["Q"]["2025-03-31"]["positive_debt_evidence"] == {"FinanceLeaseLiability": "50"}


def test_ytd_zero_notes_cableado_en_el_llamador_ytd(db, monkeypatch):
    """M2 (rama YTD): un hecho de deuda con duracion acumulada (150-290 d) en
    10-Q solo lo ve el llamador YTD; quitar su zero_notes deja la metadata sin
    el ambito YTD."""
    us_gaap = _base_payload()
    us_gaap.update(_instant({"LongTermDebt": [500, 600, 700]}))
    us_gaap["DebtLongtermAndShorttermCombinedAmount"] = {
        "units": {
            "USD": [
                {
                    "fy": 2025, "fp": "Q3", "form": "10-Q",
                    "start": "2025-01-01", "end": "2025-09-30", "val": 0,
                    "filed": "2025-10-25", "accn": "Q3ACC",
                }
            ]
        }
    }
    us_gaap["FinanceLeaseLiability"] = {
        "units": {
            "USD": [
                {
                    "fy": 2025, "fp": "Q3", "form": "10-Q",
                    "start": "2025-01-01", "end": "2025-09-30", "val": 70,
                    "filed": "2025-10-25", "accn": "Q3ACC",
                }
            ]
        }
    }
    company = _run(db, monkeypatch, us_gaap)

    notes = _document(db, company).metadata_["sec_total_debt_zero_notes"]
    assert notes["YTD"]["2025-09-30"]["reason"] == "declared_zero_contradicted_but_no_positive_total"


def test_as_of_historico_nunca_recupera_con_fuentes_actuales(db, monkeypatch):
    """Puerta as_of: en un corte de informacion la recuperacion NO se invoca
    (FMP/yfinance son fotos actuales, anacronicas ahi)."""
    calls = []

    async def _spy(*args, **kwargs):
        calls.append((args, kwargs))
        return {}

    us_gaap = _gap_payload()
    company = _run(
        db, monkeypatch, us_gaap,
        fmp_rows=[{"date": "2025-12-31", "totalDebt": 9_000_000_000}],
        as_of=date(2026, 6, 30),
        spy=_spy,
    )

    assert calls == []
    notes = _document(db, company).metadata_["sec_total_debt_zero_notes"]
    assert notes["FY"]["2025-12-31"]["reason"] == "declared_zero_contradicted_but_no_positive_total"
    assert "recovered_via" not in notes["FY"]["2025-12-31"]
    facts = {str(f.period) for f in _fy_facts(db, company, "total_debt")}
    assert "2025-12-31:FY" not in facts
