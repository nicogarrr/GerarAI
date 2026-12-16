"""Tests de contrato y regresión para las mejoras P0–P3 del equipo de expertos y prompts."""

from __future__ import annotations

import asyncio
import inspect
import json
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.llm.contracts import LLMResponse, Message, Usage
from app.models import ThesisArgumentCheck
from app.models.declared_input_value import DeclaredInputValue
from app.models.entities import (
    Base,
    Company,
    Document,
    FinancialFact,
    Tenant,
    Transcript,
)
from app.services import prompt_registry, thesis_job_service
from app.services import thesis_service as thesis
from app.services.debt_leases_service import build_debt_leases
from app.services.expert_team import coordinator as coord_mod
from app.services.expert_team import esceptico, recopilador
from app.services.expert_team import service as team_service
from app.services.expert_team import thesis_v2 as T
from app.services.expert_team import thesis_v2_experts as X
from app.services.margin_trend_service import build_margin_trend
from app.services.non_recurring_service import build_non_recurring
from app.services.value_driver_service import ValueDriverItem, ValueDriverService
from app.valuation import shareholder_irr as E
from app.valuation import shareholder_irr_rules as R
from app.valuation.consensus_sanity import StepLabel
from tests.test_thesis_v2 import _ctx

TODAY = date(2026, 12, 7)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Tenant(id=1, external_id="t1"))
        session.flush()
        session.info["tenant_id"] = 1
        yield session


def _add_company(db: Session, *, ticker: str = "SYNTH", currency: str = "EUR", company_type: str = "operating",
                 factor_tags: list[str] | None = None) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="BME" if currency == "EUR" else "NASDAQ",
        currency=currency,
        sector="Industrials",
        industry="Industrial",
        company_type=company_type,
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=factor_tags or [],
    )
    db.add(company)
    db.flush()
    return company


# ------------------------------------------------------------------ P0: reasoning_effort + orden post-commit + thesis_service


@pytest.mark.parametrize(("section_overrides", "expected"), [
    ({}, "high"),
    ({"tesis_profunda": "low"}, "low"),
    ({"tesis_profunda": ""}, None),
])
def test_provider_reasoner_uses_thesis_effort_and_respects_explicit_override(monkeypatch, section_overrides, expected):
    monkeypatch.setattr(get_settings(), "llm_reasoning_effort_by_section", section_overrides)
    seen: list[str | None] = []

    class FakeLLM:
        name = "opencode-go"

        async def complete(self, request):
            seen.append(request.reasoning_effort)
            return LLMResponse(Message("assistant", "Respuesta válida."), Usage(1, 1, 2), "deepseek-v4.1-flash", self.name)

    async def check_effort():
        reason = team_service.provider_reasoner(FakeLLM())
        assert await reason("sys", "usr", 200, "expert_team.tesis_v2_a") == "Respuesta válida."
        assert seen == [expected]

        override = team_service.provider_reasoner(FakeLLM(), reasoning_effort="max")
        await override("sys", "usr", 200, "expert_team.tesis_v2_a")
        assert seen == [expected, "max"]

    asyncio.run(check_effort())


def test_post_commit_order_experts_before_sotp_before_thesis_v2():
    src = inspect.getsource(thesis_job_service.run_thesis_job)
    i_experts = src.index("run_thesis_experts_after_commit")
    i_sotp = src.index("sotp_agents_job import attach_to_thesis_run")
    i_v2 = src.index("expert_team.thesis_v2 import attach_to_thesis_run")
    assert i_experts < i_sotp < i_v2


def test_thesis_experts_pass_market_cap_and_reconciliation_and_persist_labels(db, monkeypatch):
    company = _add_company(db, ticker="MCAP", currency="USD")
    doc = Document(
        company_id=company.id,
        tenant_id=1,
        title="10-K",
        source_type="SEC",
        source_url="https://www.sec.gov/mcap",
        published_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    db.add(doc)
    db.flush()
    db.add(
        FinancialFact(
            company_id=company.id,
            tenant_id=1,
            source_id=doc.id,
            source_type="SEC",
            metric="market_cap",
            value=Decimal("2500000000"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_quarter="FY",
            is_reported=True,
        )
    )
    from app.models.entities import ThesisVersion

    db.add(
        ThesisVersion(
            company_id=company.id,
            tenant_id=1,
            version=1,
            status="final",
            thesis_markdown="m",
            executive_summary="s",
            valuation_basis={"consensus_check": {"status": "revisar", "gap_pct": 0.4}},
        )
    )
    db.flush()

    captured: dict = {}

    async def fake_reco(*a, **kw):
        return SimpleNamespace(as_dict=lambda: {"status": "stored"})

    async def fake_blend(*a, **kw):
        return SimpleNamespace(as_dict=lambda: {"status": "full_data"})

    async def fake_sk(*a, **kw):
        captured["market_cap_usd"] = kw.get("market_cap_usd")
        captured["consensus_reconciliation"] = kw.get("consensus_reconciliation")
        b = esceptico.DriverBelief(
            driver_key="d1",
            must_believe="crecer",
            posture="abierta",
            closing_data="10-Q",
            falsifiable_kill_switch="margen < 10 %",
            inputs=("revenue_growth",),
        )
        return SimpleNamespace(beliefs=[b], as_dict=lambda: {"status": "ok", "beliefs": [b.as_dict()]})

    monkeypatch.setattr(recopilador, "run_recopilador", fake_reco)
    monkeypatch.setattr(
        "app.services.expert_team.analyst_blend.run_analyst_blend", fake_blend
    )
    monkeypatch.setattr(esceptico, "run_esceptico", fake_sk)
    from app.services.analyst_history_service import analyst_history_service

    monkeypatch.setattr(
        analyst_history_service,
        "get",
        AsyncMock(return_value=SimpleNamespace(consensus=SimpleNamespace(mean=50.0), source_url="https://x")),
    )
    monkeypatch.setattr(team_service, "provider_reasoner", lambda **kw: object())
    monkeypatch.setattr(get_settings(), "thesis_experts_enabled", True)

    out = thesis.run_thesis_experts_after_commit(db, "MCAP")
    assert captured["market_cap_usd"] == 2_500_000_000.0
    assert captured["consensus_reconciliation"] == {"status": "revisar", "gap_pct": 0.4}
    assert out is not None
    assert isinstance(out[thesis._SKEPTIC_LABELS]["revenue_growth"], StepLabel)

    row = db.scalars(
        select(DeclaredInputValue).where(DeclaredInputValue.company_id == company.id, DeclaredInputValue.input_key == X.EXPERTS_KEY)
    ).first()
    assert row is not None
    assert row.metadata_["skeptic_labels"]["revenue_growth"] == {"label": "abierta", "reason": "10-Q"}


def test_maybe_deep_narrative_skipped_when_thesis_v2_enabled(db, monkeypatch):
    from tests.test_thesis_generate_branch_gaps import VALUATION_OK, _company, _service

    _company(db)
    svc = _service(monkeypatch, VALUATION_OK)
    calls = []
    monkeypatch.setattr(thesis, "maybe_deep_narrative", lambda *a, **k: calls.append(1) or None)
    monkeypatch.setattr(get_settings(), "thesis_v2_enabled", True)

    svc._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert calls == []

    svc._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True, include_deep_narrative=True)
    assert calls == [1]


# ------------------------------------------------------------------ P0: REIT deuda_balance + non-USD currency


def test_reit_and_bank_and_leases_enable_deuda_balance_section(db, monkeypatch):
    from dataclasses import asdict

    from app.services import insider_summary, official_catalysts, shareholder_irr_service
    from app.valuation.shareholder_irr import StartingPoint

    c = _add_company(db, ticker="REIT1", currency="USD", company_type="reit")
    for kind, basis, leases, expected in (
        ("real_estate", "pe", 0.0, True),
        ("bank", "pb", 0.0, True),
        ("insurer", "pb", 0.0, True),
        ("operating", "ev_ebitda", 50.0, True),
        ("operating", "ev_ebitda", 0.0, False),
    ):
        point = asdict(StartingPoint(price=10, shares_diluted=1, revenue=100, ebitda=20, debt=5, cash=5, leases=leases))
        point["net_debt"] = 0.0
        val = {
            "status": "ok",
            "starting_point": point,
            "citations": {"annual": {}},
            "method": {"chosen": "tir_ffo" if kind == "real_estate" else "tir_ev_ebitda", "kind": kind},
        }
        monkeypatch.setattr(shareholder_irr_service, "value_company", lambda *a, _v=val, **kw: _v)
        monkeypatch.setattr(insider_summary, "insider_summary", lambda *a, **kw: {"status": "sin_datos"})
        monkeypatch.setattr(X, "expert_block", lambda *a, **kw: None)
        monkeypatch.setattr(official_catalysts, "catalysts_for", lambda *a, **kw: [])
        ctx = T.build_context(db, c, today=TODAY, tenant_id=1)
        assert ("deuda_balance" in ctx.optional) is expected


def test_analyst_estimates_use_actual_currency_not_hardcoded_usd():
    plain = _ctx()
    analysts = [
        {"firm": "Banco A", "metric": "revenue", "year": 2027, "value": 7000.0, "currency": "EUR", "as_of": "2026-11-01", "url": "https://ex.eu/a"},
        {"firm": "Banco B", "metric": "revenue", "year": 2027, "value": 7200.0, "currency": "EUR", "as_of": "2026-11-02", "url": "https://ex.eu/b"},
    ]
    ctx = replace(plain, analysts=analysts)
    m = T.thesis_markers(ctx)
    assert m["analistas.revenue.2027.mediana"].endswith("M€")
    assert m["analistas.revenue.2027.min"].endswith("M€")
    tb = T.tables(ctx)
    assert tb["analistas"]["rows"][0][3].endswith("M€")


@pytest.mark.parametrize("ccy", ["EUR", "GBP", "CHF", "CAD"])
def test_non_usd_services_support_consistent_currencies_and_reject_mismatch(db, ccy):
    c = _add_company(db, ticker=f"FX{ccy}", currency=ccy)
    doc = Document(
        company_id=c.id,
        tenant_id=1,
        title="ESEF",
        source_type="ESEF",
        source_url="https://esma.europa.eu/filing",
        published_at=datetime(2026, 3, 1, tzinfo=UTC),
    )
    db.add(doc)
    db.flush()

    def add_fact(metric, val, period, unit=ccy):
        db.add(
            FinancialFact(
                company_id=c.id,
                tenant_id=1,
                source_id=doc.id,
                source_type="ESEF",
                metric=metric,
                value=Decimal(str(val)),
                unit=unit,
                period=period,
                fiscal_quarter="FY",
                is_reported=True,
            )
        )

    # 1) debt_leases_service
    add_fact("total_debt", 1000, "2025-12-31:FY")
    add_fact("cash_and_equivalents", 300, "2025-12-31:FY")
    add_fact("operating_lease_liabilities", 150, "2025-12-31:FY")
    # Mismatched currency fact should never pollute the same-currency calculation
    add_fact("short_term_investments", 9999, "2025-12-31:FY", unit="JPY")
    # 2) margin_trend_service
    add_fact("revenue", 1000, "2024-12-31:FY")
    add_fact("gross_profit", 500, "2024-12-31:FY")
    add_fact("operating_income", 200, "2024-12-31:FY")
    add_fact("revenue", 1200, "2025-12-31:FY")
    add_fact("gross_profit", 660, "2025-12-31:FY")
    add_fact("operating_income", 300, "2025-12-31:FY")
    add_fact("net_income", 120, "2025-12-31:FY")
    # 3) non_recurring_service
    add_fact("restructuring_charges", 24, "2025-12-31:FY")
    db.flush()

    dl = build_debt_leases(db, c, TODAY)
    assert dl["status"] == "OFICIAL" and dl["unit"] == ccy
    assert dl["net_debt_ex_operating_leases"] == 700
    assert dl["net_debt_with_operating_leases"] == 850
    assert dl["short_term_investments_included"] is False

    mt = build_margin_trend(db, c, TODAY)
    assert mt["status"] == "DERIVADO" and mt["unit"] == ccy
    assert mt["series"][0]["margins"]["gross_margin"]["pct"] == pytest.approx(55.0)
    assert mt["series"][0]["margins"]["gross_margin"]["change_pp"] == pytest.approx(5.0)

    nr = build_non_recurring(db, c, TODAY)
    assert nr["status"] == "OFICIAL"
    assert nr["items"][0]["unit"] == ccy
    assert nr["items"][0]["pct_of_net_income"] == pytest.approx(20.0)


# ------------------------------------------------------------------ P1: context wiring, payload split, archetypes, cyclical, qualitative_brief


def test_part_a_and_part_b_payload_split_and_guia_analitica_and_few_shot():
    assert "EJEMPLO DE FORMATO VÁLIDO" in T.PROMPT
    assert "PERCEPCIÓN DIFERENCIADA" in T.PROMPT
    assert set(T.SECTION_GUIDES) >= {k for k, *_ in T.SECTIONS}

    ctx = replace(
        _ctx(),
        moat={"market_structure": {"structure": "oligopoly", "label": "Oligopolio"}, "durability": [
            {"moat_type": "scale", "trend": "stable", "persistence": "high", "supporting": [], "contradicting": [{"summary": "competencia"}]}
        ]},
        non_recurring={"coverage_note": "n", "items": [{"date": "2025-12-31", "label": "Reestructuración", "direction": "cargo", "amount": 50e6, "unit": "EUR", "pct_of_net_income": 10.0, "source": "ESEF"}]},
        debt_leases={"status": "OFICIAL", "date": "2025-12-31", "unit": "EUR", "net_debt_ex_operating_leases": 500e6, "operating_lease_liabilities": 100e6, "net_debt_with_operating_leases": 600e6, "note": "nota"},
        transcripts={"title": "Q3 Call", "period": "2026Q3", "prepared_remarks": [{"document": "Q3 Call", "speaker": "CEO", "role": "CEO", "text": "Prepared remarks long enough to pass."}], "qa_pushback": [{"document": "Q3 Call", "speaker": "Jane Doe", "role": "Analyst", "text": "Why did margin drop in Q3?"}]},
        arguments=[{"side": "bear", "argument": "Margen", "status": "holding"}],
        sotp={"value_per_share": 85.0, "currency": "EUR", "parts": [{"name": "Core", "method": "ev_ebitda", "status": "comercial"}], "summary": "Resumen SOTP"},
        profile="cyclical",
    )
    seen_payloads: list[tuple[str, dict]] = []

    async def reasoner(system, user, max_tokens, task):
        payload = json.loads(user)
        seen_payloads.append((task, payload))
        keys = [s["clave"] for s in payload["secciones"]]
        return json.dumps({"sections": dict.fromkeys(keys, "Texto válido con {{punto.precio}}."), "probabilidades": "simetrico", "probabilidades_razon": "equilibrado"})

    res = asyncio.run(T.write_thesis(reasoner=reasoner, ctx=ctx))
    assert res.status == "ok"
    assert len(seen_payloads) == 2
    (_t_a, p_a), (_t_b, p_b) = seen_payloads
    assert "moat" in p_a and "resumen_parte_a" not in p_a
    assert "deuda_arrendamientos" in p_a and "no_recurrentes" in p_a and "conferencia_preparada" in p_a
    assert "resumen_parte_a" in p_b and "sotp_agentes" in p_b and "argumentos_vigilar" in p_b
    assert "moat_riesgos" in p_b and "conferencia_preguntas_qa" in p_b
    assert "guia_analitica" in p_a["secciones"][0] and p_a["secciones"][0]["guia_analitica"]
    assert "cíclico" in p_a["arquetipo_guia"]
    a_markers = {x["marker"] for x in p_a["marcadores"]}
    b_markers = {x["marker"] for x in p_b["marcadores"]}
    assert "{{esc.base.tir10}}" not in a_markers and "{{esc.base.tir10}}" in b_markers
    assert "{{deuda.neta_con_alquileres}}" in a_markers and "{{sotp.valor_accion}}" in b_markers


def test_cyclical_normalization_uses_7_to_10y_mid_cycle_median():
    sp = E.StartingPoint(price=50.0, shares_diluted=100.0, revenue=1000.0, ebitda=300.0, debt=200.0, cash=100.0, currency="USD")
    # 8 years of cyclical margins: [10%, 14%, 20%, 30%, 24%, 16%, 12%, 28%] -> last3=[16%,12%,28%] (median 16%), 8y median = 18%
    margins = [0.10, 0.14, 0.20, 0.30, 0.24, 0.16, 0.12, 0.28]
    years = list(range(2018, 2026))
    revs = [1000.0] * len(years)
    earns = [r * m for r, m in zip(revs, margins, strict=True)]
    hist = R.History(years=years, revenue=revs, earnings=earns, operating_cash_flow=earns, capex=[-50.0] * len(years))

    std = R.build_scenarios(sp, hist, cyclical=False)
    cyc = R.build_scenarios(sp, hist, cyclical=True)
    assert std.drivers["base"].margin_target == pytest.approx(0.16)
    assert cyc.drivers["base"].margin_target == pytest.approx(0.18)
    assert cyc.drivers["bear"].margin_target == pytest.approx(0.10)
    assert cyc.drivers["bull"].margin_target == pytest.approx(0.30)
    assert cyc.trace["margen"]["ciclico"] is True


def test_qualitative_brief_has_sin_valoracion_zero_fair_value_zero_rating(db):
    c = _add_company(db, ticker="NODATA", currency="EUR", factor_tags=["oligopoly"])
    db.add(ThesisArgumentCheck(company_id=c.id, tenant_id=1, side="bull", argument="Escala", status="no_evaluable"))
    db.flush()

    brief = T.qualitative_brief(db, c, {"status": "insufficient_data", "reason": "sin ingresos", "warnings": ["faltan ingresos"]})
    assert brief["status"] == "SIN_VALORACION"
    assert brief["rating"] is None
    assert brief["fair_value"] is None
    assert brief["bear_value"] is None and brief["base_value"] is None and brief["bull_value"] is None
    assert brief["weighted_value_per_share"] is None
    assert brief["moat"]["market_structure"]["structure"] == "oligopoly"
    assert len(brief["arguments"]) == 1


# ------------------------------------------------------------------ P2: recopilador, esceptico, debate, coordinator


def test_recopilador_signal_words_broadened_beyond_telecom():
    words = set(recopilador.DRIVER_SIGNAL_WORDS)
    for expected in ("pricing power", "churn", "net dollar retention", "unit economics", "occupancy", "cyclical", "cet1", "combined ratio"):
        assert expected in words


def test_esceptico_receives_full_quantitative_context_and_requires_kill_switch(db):
    c = _add_company(db, ticker="SKP", currency="USD")
    doc = Document(
        company_id=c.id, tenant_id=1, title="10-K", source_type="SEC",
        source_url="https://www.sec.gov/skp", published_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    db.add(doc)
    db.flush()
    quote = "Gross margin reached 52% under multi-year contracts."
    ValueDriverService().upsert_many(
        db,
        company=c,
        tenant_id=1,
        items=[
            ValueDriverItem(
                driver_key="contrato_a",
                category="contrato",
                name="Contrato A",
                status="firmado",
                source_type="filing",
                evidence="oficial",
                source_url="https://www.sec.gov/skp",
                source_quote=quote,
                headline=True,
            )
        ],
    )
    db.add(
        Transcript(
            company_id=c.id,
            tenant_id=1,
            title="Q3 Earnings Call",
            period="2026Q3",
            transcript_text=(
                "Jane Doe, Analyst:\n"
                "Why is pricing power slowing down in the third quarter of this year?\n"
                "John Roe, CEO:\n"
                "Mix shift."
            ),
        )
    )
    db.flush()

    seen_payloads: list[dict] = []

    async def reasoner(system, user, max_tokens, task):
        payload = json.loads(user)
        seen_payloads.append(payload)
        ev_id = payload["evidence"][0]["id"]
        return json.dumps({
            "beliefs": [
                {
                    "driver_key": "contrato_a",
                    "hace_falta_creer": "mantener margen bruto > 50 %",
                    "postura": "abierta",
                    "motivo": "",
                    "dato_que_lo_cierra": "margen bruto en Q4",
                    "falsifiable_kill_switch": "margen bruto < 48 % dos trimestres",
                    "citations": [ev_id],
                    "source_quote": quote,
                }
            ]
        })

    res = asyncio.run(
        esceptico.run_esceptico(
            db,
            ctx=team_service.run_context(db, ticker="SKP"),
            reasoner=reasoner,
            market_cap_usd=1_000_000_000,
            consensus_reconciliation={"status": "revisar"},
            valuation_scenarios={"base": {"irr_10": 0.11}},
            implied_growth=0.07,
            moat_durability={"categories": [{"moat_type": "brand", "trend": "weakening"}]},
            margin_trend={"unit": "USD", "series": []},
            non_recurring={"items": [{"metric": "restructuring_charges"}]},
            enabled=True,
        )
    )
    assert res.status == "ok", res.problems
    assert res.beliefs[0].falsifiable_kill_switch == "margen bruto < 48 % dos trimestres"
    p = seen_payloads[0]
    assert p["market_cap_usd"] == 1_000_000_000.0
    assert p["implied_growth"] == 0.07
    assert "valuation_scenarios" in p and "moat_durability" in p and "margin_trend" in p and "non_recurring" in p
    assert p["qa_pushback"] and "pricing power" in p["qa_pushback"][0]["text"]


def test_coordinator_judge_uses_800_max_tokens_and_debate_prompts_upgraded():
    src = inspect.getsource(coord_mod.ExpertTeam._judge)
    assert "800" in src and "200" not in src
    assert prompt_registry.PROMPTS["thesis_debate_bull"].version == "thesis-debate-v2"
    assert "cuantitativamente" in prompt_registry.DEBATE_BULL
    assert "falsable" in prompt_registry.DEBATE_BEAR
    assert "impulsores portantes" in prompt_registry.DEBATE_JUDGE

