"""Deuda ESEF completa (bug Europa): borrowings + lease, net_debt, ND/EBITDA y ROIC.

Antes: el mapa ESEF no leía ``ifrs-full:Borrowings`` ni ``ifrs-full:LeaseLiabilities``
(solo sus desgloses, y los arrendamientos nunca entraban en la suma), ``total_debt``
solo salía de pasivos financieros corriente+no corriente y ``net_debt`` no se
derivaba nunca en la vía ESEF (sí en SEC/FMP): ND/EBITDA salía «no aplica» pese a
haber deuda, caja y EBITDA en el mismo filing, y el ROIC caía al aproximado
activos-caja. Ahora la deuda se suma con los componentes disponibles completos,
la cobertura por ejercicio queda declarada y lo incompleto sigue sin publicarse
como total (nunca se supone 0).
"""
import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Document, FinancialFact
from app.services import financial_ingestion_service as ingestion
from app.services.financial_ingestion_service import FinancialIngestionService
from app.services.metric_calculation_service import MetricCalculationService

EUR = "iso4217:EUR"
GBP = "iso4217:GBP"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _inst(val, instant):
    return {"instant": instant, "val": str(val), "decimals": 0, "lei": "L", "dims": []}


def _dur(val, y):
    return {"start": f"{y}-01-01", "end": f"{y}-12-31", "val": str(val),
            "decimals": 0, "lei": "L", "dims": []}


def _snapshot(balance, *, unit=EUR, flow=None):
    facts: dict = {}
    for y in (2025, 2024):
        for concept, value in (flow or {}).get(y, {"ifrs-full:Revenue": 1000,
                                                   "ifrs-full:ProfitLoss": 100}).items():
            facts.setdefault(concept, {}).setdefault(unit, []).append(_dur(value, y))
        facts.setdefault("ifrs-full:CashAndCashEquivalents", {}).setdefault(unit, []).append(
            _inst(100, f"{y}-12-31"))
    for concept, by_year in balance.items():
        for y, value in by_year.items():
            facts.setdefault(concept, {}).setdefault(unit, []).append(_inst(value, f"{y}-12-31"))
    return {"lei": "2138003GAT25WW1RN369", "ticker": "EU1.MC", "entity_name": "EU1 SA",
            "period_end": "2025-12-31", "fxo_id": "fxo-eu1", "fetched_at": "2026-12-15",
            "facts": facts}


def _ingest(db, monkeypatch, balance, *, unit=EUR, currency="EUR", flow=None):
    monkeypatch.setattr(ingestion.esef_connector, "read_esef_snapshot",
                        lambda ticker: _snapshot(balance, unit=unit, flow=flow))
    company = Company(ticker="EU1.MC", name="EU1 SA", exchange="BME", currency=currency,
                      sector="Industrials", industry="I", company_type="operating",
                      valuation_model="unassigned", special_sources=[],
                      special_risks=[], factor_tags=[])
    db.add(company)
    db.commit()
    asyncio.run(FinancialIngestionService().refresh_from_esef(db=db, company=company))
    facts = {(f.metric, f.period): f for f in db.scalars(
        select(FinancialFact).where(FinancialFact.company_id == company.id))}
    document = db.scalar(select(Document).where(Document.company_id == company.id))
    return company, facts, document


def test_borrowings_mas_arrendamientos_suman_y_net_debt_se_deriva(db, monkeypatch):
    _, facts, document = _ingest(db, monkeypatch, {
        "ifrs-full:ShorttermBorrowings": {2025: 100, 2024: 90},
        "ifrs-full:LongtermBorrowings": {2025: 300, 2024: 280},
        "ifrs-full:CurrentLeaseLiabilities": {2025: 20, 2024: 18},
        "ifrs-full:NoncurrentLeaseLiabilities": {2025: 80, 2024: 82},
    })
    fy = "2025-12-31:FY"
    # 100 + 300 borrowings + 20 + 80 arrendamientos IFRS 16
    assert facts[("total_debt", fy)].value == Decimal("500")
    assert facts[("total_debt", fy)].is_reported is False
    assert facts[("lease_liabilities", fy)].value == Decimal("100")  # suma de partes
    assert facts[("net_debt", fy)].value == Decimal("400")  # 500 - caja 100
    coverage = document.metadata_["esef_debt_coverage"]["2025"]
    assert coverage["basis"] == "borrowings+lease_liabilities"
    assert coverage["leases_included"] is True
    assert coverage["missing"] == []
    assert set(coverage["components"]) == {
        "borrowings_current", "borrowings_noncurrent",
        "lease_liabilities_current", "lease_liabilities_noncurrent",
    }


def test_totales_etiquetados_borrowings_y_lease(db, monkeypatch):
    # Quien solo etiqueta los totales (sin desglose) antes quedaba sin deuda.
    _, facts, document = _ingest(db, monkeypatch, {
        "ifrs-full:Borrowings": {2025: 400, 2024: 370},
        "ifrs-full:LeaseLiabilities": {2025: 100, 2024: 100},
    })
    fy = "2025-12-31:FY"
    assert facts[("total_debt", fy)].value == Decimal("500")
    assert facts[("net_debt", fy)].value == Decimal("400")
    assert document.metadata_["esef_debt_coverage"]["2025"]["components"] == [
        "borrowings_total", "lease_liabilities",
    ]


def test_pasivos_financieros_no_duplican_arrendamientos(db, monkeypatch):
    # Sobre Current/NoncurrentFinancialLiabilities no se suman los leases:
    # esa línea puede ya llevarlos dentro según la presentación.
    _, facts, document = _ingest(db, monkeypatch, {
        "ifrs-full:CurrentFinancialLiabilities": {2025: 120, 2024: 110},
        "ifrs-full:NoncurrentFinancialLiabilities": {2025: 380, 2024: 360},
        "ifrs-full:CurrentLeaseLiabilities": {2025: 20, 2024: 18},
        "ifrs-full:NoncurrentLeaseLiabilities": {2025: 80, 2024: 82},
    })
    fy = "2025-12-31:FY"
    assert facts[("total_debt", fy)].value == Decimal("500")  # 120+380, no +100
    assert facts[("lease_liabilities", fy)].value == Decimal("100")  # hecho separado
    coverage = document.metadata_["esef_debt_coverage"]["2025"]
    assert coverage["basis"] == "financial_liabilities"
    assert coverage["leases_included"] == "unknown_may_be_inside_financial_liabilities"


def test_arrendamiento_que_falta_ese_ano_no_se_supone_cero(db, monkeypatch):
    _, facts, document = _ingest(db, monkeypatch, {
        "ifrs-full:ShorttermBorrowings": {2025: 100, 2024: 90},
        "ifrs-full:LongtermBorrowings": {2025: 300, 2024: 280},
        "ifrs-full:LeaseLiabilities": {2024: 100},  # etiquetado otro año, no en 2025
    })
    assert ("total_debt", "2025-12-31:FY") not in facts
    assert ("net_debt", "2025-12-31:FY") not in facts
    assert facts[("total_debt", "2024-12-31:FY")].value == Decimal("470")
    coverage = document.metadata_["esef_debt_coverage"]["2025"]
    assert coverage["basis"] is None
    assert "lease_liabilities" in coverage["missing"]


def test_sin_arrendamientos_etiquetados_la_base_se_publica_declarada(db, monkeypatch):
    _, facts, document = _ingest(db, monkeypatch, {
        "ifrs-full:ShorttermBorrowings": {2025: 100, 2024: 90},
        "ifrs-full:LongtermBorrowings": {2025: 300, 2024: 280},
    })
    assert facts[("total_debt", "2025-12-31:FY")].value == Decimal("400")
    assert facts[("net_debt", "2025-12-31:FY")].value == Decimal("300")
    coverage = document.metadata_["esef_debt_coverage"]["2025"]
    assert coverage["leases"] == "not_reported_by_issuer"
    assert coverage["leases_included"] is False


def test_un_solo_componente_sigue_sin_total_ni_neta(db, monkeypatch):
    _, facts, document = _ingest(db, monkeypatch, {
        "ifrs-full:CurrentFinancialLiabilities": {2025: 120, 2024: 110},
    })
    assert not [m for m, _ in facts if m in ("total_debt", "net_debt")]
    assert document.metadata_["esef_debt_coverage"]["2025"]["missing"]


def test_nd_ebitda_y_roic_estandar_con_deuda_esef(db, monkeypatch):
    flow = {y: {
        "ifrs-full:Revenue": 1000,
        "ifrs-full:ProfitLoss": 144,
        "ifrs-full:ProfitLossFromOperatingActivities": 200,
        "ifrs-full:ProfitLossBeforeTax": 180,
        "ifrs-full:IncomeTaxExpenseContinuingOperations": 36,  # tipo efectivo 20 %
        "ifrs-full:DepreciationAndAmortisationExpense": 50,  # EBITDA = 250
    } for y in (2025, 2024)}
    company, facts, _ = _ingest(db, monkeypatch, {
        "ifrs-full:ShorttermBorrowings": {2025: 100, 2024: 100},
        "ifrs-full:LongtermBorrowings": {2025: 300, 2024: 300},
        "ifrs-full:CurrentLeaseLiabilities": {2025: 20, 2024: 20},
        "ifrs-full:NoncurrentLeaseLiabilities": {2025: 80, 2024: 80},
        "ifrs-full:EquityAttributableToOwnersOfParent": {2025: 600, 2024: 600},
        "ifrs-full:Assets": {2025: 2000, 2024: 2000},
    }, flow=flow)
    assert facts[("ebitda", "2025-12-31:FY")].value == Decimal("250")
    service = MetricCalculationService()
    nd_ebitda = service.calculate(db, company, "net_debt_to_ebitda", persist=False)
    assert nd_ebitda.status == "ok"
    assert nd_ebitda.value == Decimal("1.60000000")  # deuda neta 400 / EBITDA 250
    roic = service.calculate(db, company, "roic", persist=False)
    assert roic.status == "ok"
    # NOPAT 200*(1-0,20)=160; capital medio 500+600-100=1000 en ambos años
    assert roic.value == Decimal("0.16000000")
    assert roic.calculation_trace["method"] == "standard_roic"
    assert "total_debt + total_equity - cash_and_equivalents" in (
        roic.calculation_trace["invested_capital_definition"]
    )


def test_roic_aprox_etiquetado_y_gate_por_fuente_no_divisa(db, monkeypatch):
    # Emisor ESEF en GBP sin deuda desagregada: el fallback aprox. entra por
    # fuente ESEF (antes el gate EUR lo dejaba fuera) y se etiqueta con motivo.
    flow = {y: {
        "ifrs-full:Revenue": 1000,
        "ifrs-full:ProfitLoss": 100,
        "ifrs-full:ProfitLossFromOperatingActivities": 200,
        "ifrs-full:ProfitLossBeforeTax": 180,
        "ifrs-full:IncomeTaxExpenseContinuingOperations": 36,
    } for y in (2025, 2024)}
    company, _, _ = _ingest(
        db, monkeypatch,
        {"ifrs-full:Assets": {2025: 2000, 2024: 2000}},
        unit=GBP, currency="GBP", flow=flow,
    )
    service = MetricCalculationService()
    assert service._is_esef_issuer(db, company) is True
    approx = service._roic_approx_esef(db, company)
    assert approx is not None
    _value, trace = approx
    assert trace["label"] == "ROIC aprox."
    assert "sin total_debt/total_equity coherentes" in trace["approximation_reason"]


def test_sube_la_version_de_reglas_esef():
    assert ingestion.ESEF_INGESTION_RULES_VERSION >= 10
