"""Tests para FilingThesisAuditService y el grounded summary/principios en WorkProductService."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.llm import LLMResponse, Message, Usage
from app.models.entities import (
    Base,
    Claim,
    Company,
    DecisionLesson,
    Document,
    DocumentChunk,
    FinancialFact,
    InvestmentPrinciple,
    KnowledgeDocument,
    ManagementPromise,
    MarketPrice,
    ThesisVersion,
)
from app.services.filing_thesis_audit import FilingThesisAuditService, verify_verbatim_quote
from app.services.work_product_service import WorkProductService


class _FakeLLM:
    name = "fake-llm"

    def __init__(self, text: str):
        self.text = text

    async def complete(self, _req):
        return LLMResponse(
            message=Message("assistant", self.text),
            usage=Usage(input_tokens=5, output_tokens=5, total_tokens=10),
            model="deepseek-v4.1-flash",
            provider="fake",
        )


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _seed_company_and_filings(db: Session) -> tuple[Company, Document]:
    company = Company(
        ticker="ACME", name="Acme Corp", exchange="NYSE", currency="USD",
        sector="Industrials", industry="Machinery", company_type="operating",
        valuation_model="standard_dcf", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()

    prior_doc = Document(
        tenant_id=1, company_id=company.id, title="ACME 10-K 2024",
        source_type="SEC", source_url="https://www.sec.gov/Archives/edgar/data/1/2024.htm",
        published_at=datetime(2025, 2, 1, tzinfo=UTC),
        metadata_={"form": "10-K", "period_of_report": "2024-12-31"},
    )
    latest_doc = Document(
        tenant_id=1, company_id=company.id, title="ACME 10-K 2025",
        source_type="SEC", source_url="https://www.sec.gov/Archives/edgar/data/1/2025.htm",
        published_at=datetime(2026, 2, 1, tzinfo=UTC),
        metadata_={"form": "10-K", "period_of_report": "2025-12-31"},
    )
    db.add_all([prior_doc, latest_doc])
    db.flush()

    db.add_all([
        DocumentChunk(
            tenant_id=1, document_id=prior_doc.id, chunk_index=0,
            text="Guidance\nCompany expects steady demand and stable operating margins in 2025.",
        ),
        DocumentChunk(
            tenant_id=1, document_id=latest_doc.id, chunk_index=0,
            text="Guidance\nCompany expects revenue headwinds and lower operating margins in 2026 due to debt service costs.",
        ),
        DocumentChunk(
            tenant_id=1, document_id=latest_doc.id, chunk_index=1,
            text="Related Parties\nLease agreement with entity controlled by CEO increased substantially.",
        ),
    ])

    db.add_all([
        FinancialFact(
            tenant_id=1, company_id=company.id, metric="total_debt",
            value=Decimal("500000000"), unit="USD", period="2025-12-31:FY",
            fiscal_year=2025, fiscal_quarter="FY", source_id=latest_doc.id,
            source_type="SEC", is_reported=True,
        ),
        FinancialFact(
            tenant_id=1, company_id=company.id, metric="revenue",
            value=Decimal("900000000"), unit="USD", period="2025-12-31:FY",
            fiscal_year=2025, fiscal_quarter="FY", source_id=latest_doc.id,
            source_type="SEC", is_reported=True,
        ),
        MarketPrice(
            company_id=company.id, date=date(2026, 2, 2),
            open=Decimal("40"), high=Decimal("42"), low=Decimal("39"),
            close=Decimal("41"), adj_close=Decimal("41"), source="finnhub",
        ),
    ])

    thesis = ThesisVersion(
        tenant_id=1, company_id=company.id, version=1, status="published",
        thesis_markdown="Tesis ACME", executive_summary="Demanda sólida y baja deuda.",
        rating="buy", current_price=Decimal("41"), base_value=Decimal("55"),
        margin_of_safety=Decimal("0.2545"),
        invalidation_rules=[
            {"metric": "metrica:total_debt", "operator": ">", "threshold": 400000000},
            {"metric": "metrica:revenue", "operator": "<", "threshold": 500000000},
        ],
    )
    db.add(thesis)
    db.flush()

    db.add_all([
        Claim(
            tenant_id=1, company_id=company.id, thesis_version_id=thesis.id,
            statement="Ingresos superan 800M USD de forma recurrente", status="verified",
        ),
        Claim(
            tenant_id=1, company_id=company.id, thesis_version_id=thesis.id,
            statement="Operating margins remain immune to demand headwinds", status="uncertain",
        ),
    ])
    db.add_all([
        ManagementPromise(
            tenant_id=1, company_id=company.id,
            promise="Mantener ingresos por encima de 800M USD",
            promise_date=date(2025, 3, 1), expected_period="FY2025", status="met",
        ),
        ManagementPromise(
            tenant_id=1, company_id=company.id,
            promise="Reducir deuda bruta por debajo de 350M USD",
            promise_date=date(2025, 3, 1), expected_period="FY2025", status="missed",
        ),
    ])
    kdoc = KnowledgeDocument(
        tenant_id=1, title="Manual", author="Autor", document_type="book", status="ready",
    )
    db.add(kdoc)
    db.flush()
    db.add(InvestmentPrinciple(
        tenant_id=1, knowledge_document_id=kdoc.id,
        principle="Evitar empresas cuya deuda total supere los umbrales de seguridad.",
        principle_fingerprint="p-debt", category="balance_sheet",
        exact_fragment="evitar deuda excesiva", status="approved",
    ))
    db.add(DecisionLesson(
        tenant_id=1, company_id=company.id, taxonomy="ignoring_balance_sheet",
        lesson="Revisar siempre los vencimientos de deuda antes de ampliar.",
        future_application="Comprobar deuda neta y cobertura de intereses.",
        status="approved",
    ))
    db.commit()
    # Otro tenant (no debe filtrarse)
    db.info["tenant_id"] = 2
    db.add(InvestmentPrinciple(
        tenant_id=2, knowledge_document_id=kdoc.id,
        principle="PRINCIPIO SECRETO TENANT 2", principle_fingerprint="p-t2",
        category="risk", exact_fragment="secreto t2", status="approved",
    ))
    db.commit()
    db.info["tenant_id"] = 1
    return company, latest_doc


def test_filing_thesis_audit_confirms_weakens_and_flags_principle_tensions(db):
    company, latest_doc = _seed_company_and_filings(db)
    verdict = FilingThesisAuditService().audit(db, company, document=latest_doc)

    assert verdict["ticker"] == "ACME"
    assert verdict["status"] == "ok"
    assert verdict["llm_enhanced"] is False

    # Regla revenue not_crossed + promesa cumplida en confirmed_claims
    confirmed_stmts = [c["statement"] for c in verdict["confirmed_claims"]]
    assert any("Ingresos" in s or "800M" in s or "revenue" in s.lower() for s in confirmed_stmts)

    # Regla total_debt > 400M crossed + promesa missed en contradicted_or_weakened_claims
    weakened_stmts = [c["statement"] for c in verdict["contradicted_or_weakened_claims"]]
    assert any("total_debt" in s or "Deuda" in s or "350M" in s for s in weakened_stmts)

    # Guidance delta con cita literal verificada
    assert verdict["guidance_delta"]["provenance"] == "OFICIAL"
    assert verdict["guidance_delta"]["promises"]
    assert verdict["guidance_delta"]["filing_section_changes"]

    # Tensión con principio aprobado (y sin fuga del tenant 2)
    assert len(verdict["principle_tensions"]) >= 1
    assert "PRINCIPIO SECRETO TENANT 2" not in str(verdict)


def test_filing_thesis_audit_verbatim_quote_guard_and_llm_fallback(db):
    company, latest_doc = _seed_company_and_filings(db)
    assert verify_verbatim_quote("Company expects revenue headwinds", ["Company expects revenue headwinds in 2026"]) is not None
    assert verify_verbatim_quote("Cita totalmente inventada por el modelo", ["Texto real"]) is None

    # LLM que inventa cita falsa -> se descarta la cita falsa; si inventa cifra -> fallback determinista
    bad_llm = _FakeLLM('{"summary": "La deuda subió 743219 millones.", "verified_notes": [{"statement": "x", "verbatim_quote": "inventada"}]}')
    out = asyncio.run(FilingThesisAuditService().audit_with_llm(db, company, document=latest_doc, provider=bad_llm))
    assert out["llm_enhanced"] is False
    assert "743219" not in str(out)


def test_work_product_includes_principles_lessons_and_grounded_summary(db):
    company, _ = _seed_company_and_filings(db)
    wp = WorkProductService().generate(db, product_type="one_page_memo", company=company)

    assert "principles_and_lessons" in wp["sections"]
    pl = wp["sections"]["principles_and_lessons"]
    assert len(pl["principles"]) == 1
    assert len(pl["lessons"]) == 1
    assert "PRINCIPIO SECRETO TENANT 2" not in wp["markdown"]
    assert "## Principios y lecciones del usuario" in wp["markdown"]

    # Resumen con marcadores {{marker}} válidos
    good_llm = _FakeLLM("Precio actual {{precio_mercado}}, valor base {{valor_base}} con margen {{margen_seguridad}}.")
    res_ok = asyncio.run(WorkProductService.grounded_executive_summary(wp, provider=good_llm))
    assert res_ok["used_llm"] is True
    assert "$41" in res_ok["summary"]
    assert "$55" in res_ok["summary"]
    assert "{{" not in res_ok["summary"]

    # Resumen LLM con dígitos crudos inventados -> rechazado, fallback determinista
    bad_llm = _FakeLLM("El valor es 999 dólares según mi estimación.")
    res_fallback = asyncio.run(WorkProductService.grounded_executive_summary(wp, provider=bad_llm))
    assert res_fallback["used_llm"] is False
    assert res_fallback["marker_verified"] is False
    assert "999" not in res_fallback["summary"]
