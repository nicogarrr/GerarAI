"""Tests para el planificador composicional de 2 niveles sobre ReadRegistry."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.llm import LLMResponse, Message, ToolCall, Usage
from app.models.entities import (
    Base,
    Catalyst,
    Claim,
    Company,
    DecisionLesson,
    FinancialFact,
    Form144Notice,
    InsiderFiling,
    InsiderTransaction,
    InvestmentPrinciple,
    KnowledgeChunk,
    KnowledgeDocument,
    ManagementPromise,
    MarketPrice,
    MarketRegimeSnapshot,
    MemoryItem,
    Portfolio,
    Position,
    ThesisVersion,
    Transaction,
)
from app.services.brain_compositional_planner import (
    build_compositional_registry,
    is_compositional_query,
    run_compositional_plan,
)
from app.services.chat_service import ChatService
from app.services.read_tool_registry import (
    COMPOSITIONAL_ALLOWED,
    ReadContext,
    ReadToolError,
    bounded_read_result,
)


class _StubPlannerProvider:
    name = "stub-planner"
    supported_capabilities = frozenset({"tool_calling"})

    def __init__(self, *, tool_calls: list[ToolCall] | None = None, synth_text: str | None = None):
        self.tool_calls = tool_calls or []
        self.synth_text = synth_text
        self.requests: list = []

    async def complete(self, request):
        self.requests.append(request)
        if request.tools and self.tool_calls:
            return LLMResponse(
                message=Message("assistant", "", tool_calls=self.tool_calls),
                usage=Usage(input_tokens=10, output_tokens=10, total_tokens=20),
                model="deepseek-v4.1-flash",
                provider="stub-planner",
                tool_calls=tuple(self.tool_calls),
            )
        return LLMResponse(
            message=Message("assistant", self.synth_text or "**OFICIAL**\n- Dato.\n\n**INFERIDO**\n- Análisis.\n\n**SIN_DATOS**\n- Ninguno."),
            usage=Usage(input_tokens=10, output_tokens=10, total_tokens=20),
            model="deepseek-v4.1-flash",
            provider="stub-planner",
        )


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        _seed_data(session)
        yield session


def _seed_data(db: Session) -> None:
    aapl = Company(
        ticker="AAPL", name="Apple Inc.", exchange="NASDAQ", currency="EUR",
        sector="Tech", industry="Hardware", company_type="operating",
        valuation_model="standard_dcf", domicile_country="US",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    msft = Company(
        ticker="MSFT", name="Microsoft Corp", exchange="NASDAQ", currency="EUR",
        sector="Software", industry="Cloud", company_type="operating",
        valuation_model="standard_dcf", domicile_country="US",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add_all([aapl, msft])
    db.flush()

    portfolio = Portfolio(tenant_id=1, name="Main", base_currency="EUR", is_default=True)
    db.add(portfolio)
    db.flush()

    db.add_all([
        Position(
            tenant_id=1, portfolio_id=portfolio.id, company_id=aapl.id,
            quantity=Decimal("10"), average_cost=Decimal("100"),
            market_price=Decimal("150"), market_value=Decimal("1500"),
            market_value_base=Decimal("1500"), cost_basis_base=Decimal("1000"),
            currency="EUR", base_currency="EUR", as_of=date.today(),
        ),
        Position(
            tenant_id=1, portfolio_id=portfolio.id, company_id=msft.id,
            quantity=Decimal("5"), average_cost=Decimal("200"),
            market_price=Decimal("200"), market_value=Decimal("1000"),
            market_value_base=Decimal("1000"), cost_basis_base=Decimal("1000"),
            currency="EUR", base_currency="EUR", as_of=date.today(),
        ),
        Transaction(
            tenant_id=1, portfolio_id=portfolio.id, company_id=aapl.id,
            action="buy", quantity=Decimal("10"), price=Decimal("100"),
            currency="EUR", trade_date=date.today() - timedelta(days=200),
        ),
    ])

    db.add_all([
        MarketPrice(
            company_id=aapl.id, date=date.today(), open=Decimal("149"),
            high=Decimal("151"), low=Decimal("148"), close=Decimal("150"),
            adj_close=Decimal("150"), source="finnhub",
        ),
        FinancialFact(
            tenant_id=1, company_id=aapl.id, metric="revenue",
            value=Decimal("394000000000"), unit="USD", period="2025-09-30:FY",
            fiscal_year=2025, fiscal_quarter="FY", source_type="SEC", is_reported=True,
        ),
    ])

    thesis = ThesisVersion(
        tenant_id=1, company_id=aapl.id, version=1, status="published",
        thesis_markdown="Tesis Apple", executive_summary="Ecosistema con poder de fijación de precios.",
        rating="buy", bear_value=Decimal("120"), base_value=Decimal("180"),
        bull_value=Decimal("210"), margin_of_safety=Decimal("0.16"),
        invalidation_rules=[{"metric": "metrica:revenue", "operator": "<", "threshold": 300000000000}],
    )
    db.add(thesis)
    db.flush()
    db.add(Claim(
        tenant_id=1, company_id=aapl.id, thesis_version_id=thesis.id,
        statement="Servicios crece por encima de hardware", status="verified",
        confidence=Decimal("0.9"),
    ))

    db.add(Catalyst(
        tenant_id=1, company_id=aapl.id, title="Resultados Q4",
        catalyst_type="earnings", due_date=date.today() + timedelta(days=15),
        materiality_score=8, status="open",
    ))
    db.add(ManagementPromise(
        tenant_id=1, company_id=aapl.id, promise="Margen bruto estable por encima del 45%",
        promise_date=date.today() - timedelta(days=60), expected_period="FY2025",
        status="met",
    ))
    filing = InsiderFiling(
        tenant_id=1, accession_number="0001-26-0001", issuer_cik="0000320193",
        issuer_ticker="AAPL", form="4", filing_date=(date.today() - timedelta(days=10)).isoformat(),
        parser_version="v1",
    )
    db.add(filing)
    db.flush()
    db.add(InsiderTransaction(
        tenant_id=1, fingerprint="fp-ins-1", filing_id=filing.id,
        accession_number="0001-26-0001", form="4", issuer_ticker="AAPL",
        insider="Tim Cook", code="S", shares=1000.0,
        tx_date=(date.today() - timedelta(days=11)).isoformat(),
    ))
    db.add(Form144Notice(
        tenant_id=1, accession_number="0001-144-001", form="144",
        issuer_cik="0000320193", issuer_ticker="AAPL",
        seller_name="Tim Cook", shares_to_sell=1000.0,
        filing_date=(date.today() - timedelta(days=12)).isoformat(),
        parser_version="v1",
    ))

    kdoc = KnowledgeDocument(
        tenant_id=1, title="Numantia Patrimonio - Carta 2025",
        author="Numantia Patrimonio", document_type="fund_letter", status="ready",
    )
    db.add(kdoc)
    db.flush()
    db.add(KnowledgeChunk(
        tenant_id=1, knowledge_document_id=kdoc.id, chunk_index=0,
        content="Preferimos negocios con poder de fijación de precios y retornos sobre capital elevados.",
    ))
    db.add(InvestmentPrinciple(
        tenant_id=1, knowledge_document_id=kdoc.id,
        principle="Evitar dilución excesiva y exigir retornos altos sobre el capital.",
        principle_fingerprint="fp-1", category="capital_allocation",
        exact_fragment="retornos sobre capital elevados",
        author="Numantia Patrimonio", confidence=Decimal("0.9"), status="approved",
    ))
    db.add(DecisionLesson(
        tenant_id=1, company_id=aapl.id, taxonomy="valuation_anchoring",
        lesson="No pagar múltiplos extremos sin margen de seguridad.",
        future_application="Validar valoración base antes de ampliar.",
        status="approved",
    ))
    db.add(MemoryItem(
        tenant_id=1, company_id=aapl.id, scope="company",
        content="Vigilar peso máximo del 25% en AAPL.", importance=8, status="active",
    ))
    db.add(MarketRegimeSnapshot(
        snapshot_date=date.today(), coverage="ok",
        metrics={"vix_us": {"value": 15.2}}, probabilities={"expansion": 0.8},
        input_hash="chk-1", model_version="macro-context-hmm-v2",
        generated_at=datetime.now(UTC),
    ))

    db.commit()

    # Datos de otro tenant que NUNCA deben filtrarse
    db.info["tenant_id"] = 2
    db.add(InvestmentPrinciple(
        tenant_id=2, knowledge_document_id=kdoc.id,
        principle="SECRETO TENANT 2", principle_fingerprint="fp-t2",
        category="risk", exact_fragment="secreto", status="approved",
    ))
    db.commit()
    db.info["tenant_id"] = 1


def test_registry_authorization_and_32kb_cap(db):
    reg = build_compositional_registry(db, expected_tenant_id="1", expected_user_id="u1")
    assert {d.name for d in reg.definitions()} == set(COMPOSITIONAL_ALLOWED)

    # Cross-tenant rechazado fail-closed
    with pytest.raises(ReadToolError, match="no autorizada"):
        asyncio.run(
            reg.execute(
                ReadContext(principal_id="u1", tenant_id="2"),
                ToolCall(id="c1", name="company_profile_bundle", arguments={"ticker": "AAPL"}),
            )
        )
    # Argumentos con tenant_id extra rechazados
    with pytest.raises(ReadToolError, match="Argumentos inválidos"):
        asyncio.run(
            reg.execute(
                ReadContext(principal_id="u1", tenant_id="1"),
                ToolCall(id="c2", name="company_profile_bundle", arguments={"ticker": "AAPL", "tenant_id": "2"}),
            )
        )
    # Tope de 32 KB garantizado por bounded_read_result
    big = bounded_read_result(
        source_id="test:big",
        as_of=datetime.now(UTC),
        data={"items": ["x" * 2000 for _ in range(30)]},
    )
    assert big.data["truncated"] is True


def test_all_nine_compositional_tools_and_tenant_isolation(db):
    reg = build_compositional_registry(db, expected_tenant_id="1", expected_user_id="u1")
    ctx = ReadContext.from_user(tenant_id="1", user_id="u1")

    calls = [
        ToolCall(id="1", name="simulate_sale_tax", arguments={"ticker": "AAPL", "quantity": 5.0}),
        ToolCall(
            id="2",
            name="simulate_portfolio_whatif",
            arguments={
                "legs": [
                    {"ticker": "AAPL", "action": "sell", "quantity": 4.0, "price": 150.0},
                    {"ticker": "MSFT", "action": "buy", "quantity": 3.0, "price": 200.0},
                ]
            },
        ),
        ToolCall(id="3", name="company_profile_bundle", arguments={"ticker": "AAPL"}),
        ToolCall(id="4", name="company_signals", arguments={"ticker": "AAPL"}),
        ToolCall(id="5", name="thesis_and_drift", arguments={"ticker": "AAPL"}),
        ToolCall(id="6", name="user_principles_and_lessons", arguments={"ticker": "AAPL"}),
        ToolCall(id="7", name="search_knowledge_rag", arguments={"query": "poder de fijación de precios"}),
        ToolCall(id="8", name="macro_and_regime", arguments={}),
        ToolCall(id="9", name="generate_work_product", arguments={"product_type": "one_page_memo", "ticker": "AAPL"}),
    ]
    results = {
        call.name: asyncio.run(reg.execute(ctx, call))
        for call in calls
    }

    assert results["simulate_sale_tax"].data["estimated_irpf_eur"] > 0
    assert results["simulate_portfolio_whatif"].data["status"] == "ok"
    assert results["company_profile_bundle"].data["latest_price"]["close"] == 150.0
    assert len(results["company_signals"].data["catalysts"]) == 1
    assert len(results["company_signals"].data["promises"]) == 1
    assert len(results["company_signals"].data["insiders"]) == 1
    assert results["thesis_and_drift"].data["thesis"]["version"] == 1
    principles = results["user_principles_and_lessons"].data["principles"]
    assert len(principles) == 1
    assert "SECRETO TENANT 2" not in str(principles)
    assert results["search_knowledge_rag"].data["status"] == "ok"
    assert results["macro_and_regime"].data["regime_label"] == "expansion"
    assert results["generate_work_product"].data["status"] == "ok"


def test_swap_devils_advocate_and_consejo_via_chat_service(db):
    provider = _StubPlannerProvider()

    # 1. Rotación A->B (swap)
    swap_resp = asyncio.run(
        ChatService(provider=provider).answer(
            db, "Si vendo 4 AAPL para comprar 3 MSFT, ¿qué impacto tiene en mi cartera e IRPF?", "global", None
        )
    )
    assert swap_resp.llm_trace["path"] == "compositional_planner"
    assert swap_resp.llm_trace["mode"] == "swap"
    assert "simulate_sale_tax" in swap_resp.llm_trace["tools_called"]
    assert "simulate_portfolio_whatif" in swap_resp.llm_trace["tools_called"]
    assert "**OFICIAL**" in swap_resp.answer and "**INFERIDO**" in swap_resp.answer

    # 2. Abogado del diablo pre-operación
    da_resp = asyncio.run(
        ChatService(provider=provider).answer(
            db, "Haz de abogado del diablo antes de comprar AAPL", "global", None
        )
    )
    assert da_resp.llm_trace["path"] == "compositional_planner"
    assert da_resp.llm_trace["mode"] == "devils_advocate"
    assert set(da_resp.llm_trace["tools_called"]) == {
        "company_profile_bundle",
        "company_signals",
        "thesis_and_drift",
        "user_principles_and_lessons",
    }

    # 3. Consejo de Gestores
    council_resp = asyncio.run(
        ChatService(provider=provider).answer(
            db, "¿Qué dirían Buffett y Numantia sobre AAPL hoy?", "global", None
        )
    )
    assert council_resp.llm_trace["path"] == "compositional_planner"
    assert council_resp.llm_trace["mode"] == "consejo_gestores"
    assert "search_knowledge_rag" in council_resp.llm_trace["tools_called"]


def test_multidomain_llm_tool_calling_and_ungrounded_number_guard(db):
    # Tool calling planifica las lecturas, pero no reescribe sus resultados.
    provider = _StubPlannerProvider(
        tool_calls=[
            ToolCall(id="tc1", name="company_profile_bundle", arguments={"ticker": "AAPL"}),
            ToolCall(id="tc2", name="macro_and_regime", arguments={}),
        ],
        synth_text="Apple cotiza a 743219 USD y subirá un 87,65 %.",
    )
    resp = asyncio.run(
        run_compositional_plan(
            db,
            question="Analiza el valor justo de AAPL, sus catalizadores y el régimen de mercado VIX.",
            provider=provider,
        )
    )
    assert resp is not None
    assert resp.llm_trace["mode"] == "multi_domain"
    assert resp.llm_trace["generated"] is False
    assert len(provider.requests) == 1
    assert "743219" not in resp.answer
    assert "**OFICIAL**" in resp.answer


def test_tier1_single_intent_non_regression(db):
    # Pregunta simple de IRPF no debe entrar al planificador composicional
    assert is_compositional_query("¿Cuánto IRPF pagaría si vendo hoy todo AAPL?", db=db) is False
    assert is_compositional_query("¿Qué diría Numantia de mi cartera?", db=db) is False
    assert is_compositional_query("Compra 10 acciones de AAPL", db=db) is False

    resp_irpf = asyncio.run(
        ChatService(provider=_StubPlannerProvider()).answer(
            db, "¿Cuánto IRPF pagaría si vendo hoy todo AAPL?", "global", None
        )
    )
    assert resp_irpf.llm_trace["path"] == "portfolio_sale_tax"


def test_error_reasons_are_redacted(db, monkeypatch):
    """El reason de un error llega al LLM y a la UI: nunca str(exc) en crudo
    (podria llevar credenciales). Mismo criterio que knowledge_library_service."""
    from app.services import brain_compositional_planner as planner
    from app.services.portfolio_whatif_service import WhatIfError

    reg = build_compositional_registry(db, expected_tenant_id="1", expected_user_id="u1")
    ctx = ReadContext.from_user(tenant_id="1", user_id="u1")

    def boom_whatif(self, db, modifications):
        raise WhatIfError("fallo con api_key=SECRET123 en la URL")

    def boom_product(self, db, product_type, company, years):
        raise ValueError("fallo con password=SECRET456")

    monkeypatch.setattr(planner.PortfolioWhatIfService, "simulate", boom_whatif)
    monkeypatch.setattr(planner.WorkProductService, "generate", boom_product)

    whatif = asyncio.run(reg.execute(ctx, ToolCall(
        id="w", name="simulate_portfolio_whatif",
        arguments={"legs": [{"ticker": "AAPL", "action": "sell", "quantity": 1.0}]},
    )))
    product = asyncio.run(reg.execute(ctx, ToolCall(
        id="p", name="generate_work_product",
        arguments={"product_type": "one_page_memo", "ticker": "AAPL"},
    )))

    assert whatif.data["status"] == "SIN_DATOS"
    assert "SECRET123" not in whatif.data["reason"] and "REDACTED" in whatif.data["reason"]
    assert product.data["status"] == "SIN_DATOS"
    assert "SECRET456" not in product.data["reason"] and "REDACTED" in product.data["reason"]


def test_company_profile_provenance_uses_real_builder_status(db, monkeypatch):
    """La procedencia de deuda/no-recurrentes/margen es el status real del
    builder (OFICIAL/DERIVADO), no SIN_DATOS por comparar con "ok"."""
    from app.services import brain_compositional_planner as planner

    monkeypatch.setattr(
        planner, "build_debt_leases",
        lambda db, company: {"status": "OFICIAL", "parts": {}},
    )
    monkeypatch.setattr(
        planner, "build_non_recurring",
        lambda db, company: {"status": "OFICIAL"},
    )
    monkeypatch.setattr(
        planner, "build_margin_trend",
        lambda db, company: {"status": "DERIVADO"},
    )

    reg = build_compositional_registry(db, expected_tenant_id="1", expected_user_id="u1")
    ctx = ReadContext.from_user(tenant_id="1", user_id="u1")
    result = asyncio.run(reg.execute(ctx, ToolCall(
        id="p1", name="company_profile_bundle", arguments={"ticker": "AAPL"},
    )))

    assert result.data["debt_leases"]["status"] == "OFICIAL"
    assert result.data["debt_leases"]["provenance"] == "OFICIAL"
    assert result.data["non_recurring"]["provenance"] == "OFICIAL"
    assert result.data["margin_trend"]["status"] == "DERIVADO"
    # El margen es un calculo sobre hechos oficiales: DERIVADO, no OFICIAL.
    assert result.data["margin_trend"]["provenance"] == "DERIVADO"

    # Sin datos en los builders -> procedencia SIN_DATOS, sin mentir OFICIAL.
    monkeypatch.setattr(
        planner, "build_debt_leases", lambda db, company: {"status": "SIN_DATOS"},
    )
    monkeypatch.setattr(
        planner, "build_non_recurring", lambda db, company: {"status": "SIN_DATOS"},
    )
    monkeypatch.setattr(
        planner, "build_margin_trend", lambda db, company: {"status": "SIN_DATOS"},
    )
    result = asyncio.run(reg.execute(ctx, ToolCall(
        id="p2", name="company_profile_bundle", arguments={"ticker": "AAPL"},
    )))
    assert result.data["debt_leases"]["provenance"] == "SIN_DATOS"
    assert result.data["non_recurring"]["provenance"] == "SIN_DATOS"
    assert result.data["margin_trend"]["provenance"] == "SIN_DATOS"


@pytest.mark.parametrize(
    "shorts_status, expected",
    [
        ("available", "ok"),
        ("stale", "ok"),
        ("degraded", "SIN_DATOS"),
        ("empty", "SIN_DATOS"),
    ],
)
def test_company_signals_shorts_count_toward_has_any(db, monkeypatch, shorts_status, expected):
    """MSFT no tiene ninguna otra senal en el seed: has_any depende solo de
    los shorts. available/stale (payload guardado) cuentan; degraded
    (payload no verificable) y empty no."""
    from app.services import brain_compositional_planner as planner

    monkeypatch.setattr(
        planner, "read_shorts", lambda db, company: {"status": shorts_status},
    )

    reg = build_compositional_registry(db, expected_tenant_id="1", expected_user_id="u1")
    ctx = ReadContext.from_user(tenant_id="1", user_id="u1")
    result = asyncio.run(reg.execute(ctx, ToolCall(
        id="s1", name="company_signals", arguments={"ticker": "MSFT"},
    )))

    assert result.data["shorts"]["status"] == shorts_status
    assert result.data["status"] == expected


@pytest.mark.parametrize("scope", ["any", "public", "private"])
def test_planner_forwards_rag_corpus_and_cites_passage(db, monkeypatch, scope):
    from app.services import brain_compositional_planner as planner
    from app.services.unified_retrieval import RetrievedPassage, UnifiedResult

    captured = {}
    excerpt = "El margen de seguridad exige valorar el negocio con prudencia."

    def fake_unified(question, **kwargs):
        captured.update(kwargs)
        return UnifiedResult(passages=[RetrievedPassage(
            origin="knowledge_rag_v2", verified=True, verification="citation_hash",
            text=excerpt, title="Carta sintética", label="kr:cbr15", page_number=2,
        )])

    monkeypatch.setattr(planner, "retrieve_unified", fake_unified)
    registry = build_compositional_registry(db, expected_tenant_id="1", expected_user_id="u1")
    ctx = ReadContext.from_user(tenant_id="1", user_id="u1")
    call = ToolCall(id="cbr15", name="search_knowledge_rag", arguments={"query": "margen de seguridad", "corpus": scope})
    result = asyncio.run(registry.execute(ctx, call))
    assert captured["corpus_scope"] == scope
    answer, sections, sources, _ = planner._format_tool_synthesis_es(
        mode="consejo_gestores", question="margen de seguridad", results=[(call, result.data)],
    )
    assert excerpt in answer
    assert sections[1].citations == ["knowledge_chunk:kr:cbr15"]
    assert any(s["type"] == "knowledge_chunk" and s["id"] == "kr:cbr15" and s["page_number"] == 2 for s in sources)


def test_multi_domain_synthesis_keeps_both_executions_of_the_same_tool(db):
    company = db.scalar(select(Company).where(Company.ticker == "MSFT"))
    assert company is not None
    db.add(FinancialFact(
        tenant_id=1, company_id=company.id, metric="revenue", value=Decimal("285000000000"),
        unit="USD", period="2025-06-30:FY", fiscal_year=2025, fiscal_quarter="FY",
        source_type="SEC", is_reported=True,
    ))
    db.commit()
    provider = _StubPlannerProvider(tool_calls=[
        ToolCall(id="tc1", name="company_profile_bundle", arguments={"ticker": "AAPL"}),
        ToolCall(id="tc2", name="company_profile_bundle", arguments={"ticker": "MSFT"}),
    ])
    response = asyncio.run(run_compositional_plan(
        db, question="Analiza el valor justo de AAPL, sus catalizadores y el régimen de mercado VIX comparando con MSFT.",
        provider=provider,
    ))
    assert response is not None and len(provider.requests) == 1
    assert response.llm_trace["tools_called"] == ["company_profile_bundle", "company_profile_bundle"]
    assert {source["id"] for source in response.sources} == {"company:AAPL", "company:MSFT"}
    assert "AAPL revenue (2025-09-30:FY): 394000000000.0 USD" in response.answer
    assert "MSFT revenue (2025-06-30:FY): 285000000000.0 USD" in response.answer
    assert not response.insufficient_data


@pytest.mark.parametrize('claim', [
    'El precio de Apple es de 7 EUR por acción.',
    'Los ingresos de Apple han crecido un 4 %.',
    'Apple registra un precio de €7 por acción.',
])
def test_multidomain_single_digit_financial_claim_needs_tool_evidence(db, claim):
    provider = _StubPlannerProvider(
        tool_calls=[ToolCall(id='tc1', name='company_profile_bundle', arguments={'ticker': 'AAPL'}),
                    ToolCall(id='tc2', name='macro_and_regime', arguments={})],
        synth_text=claim,
    )
    response = asyncio.run(run_compositional_plan(
        db, question='Analiza el valor justo de AAPL, sus catalizadores y el régimen de mercado VIX. ¿7 EUR y 4 %?',
        provider=provider,
    ))
    assert response is not None and len(provider.requests) == 1
    assert response.llm_trace['generated'] is False
    assert claim not in response.answer


def test_small_unit_detector_does_not_treat_ordinary_counts_as_figures():
    from app.services.brain_compositional_planner import _small_unit_figures

    assert _small_unit_figures('1. Motivo: hay 3 puntos y una tesis v4.') == set()
    assert _small_unit_figures('4 euros y −7 %') == {(4, 'eur'), (-7, '%')}
    assert _small_unit_figures('0,7 USD o 14 %') == set()
    assert _small_unit_figures("7.0 EUR") == _small_unit_figures("7 euros")


@pytest.mark.parametrize('candidate', [
    'El beneficio neto de Apple fue de 394000000000 EUR.',
    'Apple aprobó la venta de todo su negocio de servicios.',
])
def test_multidomain_user_answer_preserves_evidence_not_unsourced_prose(db, candidate):
    provider = _StubPlannerProvider(
        tool_calls=[
            ToolCall(id='tc1', name='company_profile_bundle', arguments={'ticker': 'AAPL'}),
            ToolCall(id='tc2', name='macro_and_regime', arguments={}),
        ],
        synth_text=candidate,
    )
    result = asyncio.run(run_compositional_plan(
        db, question='Analiza el valor justo de AAPL, sus catalizadores y el régimen de mercado VIX.',
        provider=provider,
    ))
    assert result is not None
    assert result.llm_trace['mode'] == 'multi_domain'
    assert candidate not in result.answer
    assert not result.llm_trace['generated'] and result.model == 'deterministic'
    assert len(provider.requests) == 1 and provider.requests[0].tools
    assert 'AAPL revenue (2025-09-30:FY): 394000000000.0 USD' in result.answer
    assert any(source['id'] == 'company:AAPL' for source in result.sources)
    assert not result.insufficient_data



def test_multidomain_uses_useful_reads_even_without_planning_provider(db):
    result = asyncio.run(run_compositional_plan(
        db, question="Analiza el valor justo de AAPL, sus catalizadores y el régimen de mercado VIX.",
    ))
    assert result is not None and not result.insufficient_data
    assert result.llm_trace["mode"] == "multi_domain"
    assert result.llm_trace["provider_calls"] == 0
    assert "AAPL revenue (2025-09-30:FY): 394000000000.0 USD" in result.answer
    assert any(source["id"] == "company:AAPL" for source in result.sources)


@pytest.mark.parametrize(("exchange", "lot_quantity", "expected"), [
    ("OTC", "10", "regla de un año"),
    ("XMAD", "10", "regla de dos meses"),
    ("BME", "10", "tratamiento de la recompra pendiente"),
    ("OTC", "5", "tratamiento de la recompra pendiente"),
])
def test_full_multidomain_sale_plan_synthesizes_repurchase_without_legacy_key(db, exchange, lot_quantity, expected):
    company = db.scalar(select(Company).where(Company.ticker == "AAPL"))
    holding = db.scalar(select(Position).where(Position.company_id == company.id))
    lot = db.scalar(select(Transaction).where(Transaction.company_id == company.id))
    company.exchange = exchange
    holding.market_value = holding.market_value_base = Decimal("500")
    lot.quantity = Decimal(lot_quantity)
    db.commit()
    provider = _StubPlannerProvider(tool_calls=[
        ToolCall(id="tax", name="simulate_sale_tax", arguments={"ticker": "AAPL", "quantity": 5}),
        ToolCall(id="profile", name="company_profile_bundle", arguments={"ticker": "AAPL"}),
    ])
    result = asyncio.run(run_compositional_plan(
        db, question="Simula el IRPF si vendo AAPL y analiza su valor justo y catalizadores.", provider=provider,
    ))
    assert result is not None and result.model == "deterministic"
    assert result.llm_trace["mode"] == "multi_domain"
    assert "simulate_sale_tax" in result.llm_trace["tools_called"]
    assert expected in result.answer
    if expected != "regla de dos meses":
        assert "regla de dos meses" not in result.answer
    assert "AAPL revenue" in result.answer
