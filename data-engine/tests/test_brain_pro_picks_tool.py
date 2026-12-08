"""Por qué salió (o no) una compañía en ProPicks (PR-H): solo lo guardado.

El candidato se lee del último run COMPLETADO (uno en curso se declara, no
se mezcla); gates fallidos traducidos por prefijo conocido y crudos si no;
cada bloque del cruce (catalizadores, consenso, notas, revisión IA) ausente
se declara. Cifra ausente = N/D; nada se recalcula ni se inventa.
"""

import asyncio
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company
from app.models.analyst_consensus_snapshot import AnalystConsensusSnapshot
from app.models.analyst_note import AnalystNote
from app.models.entities import Base, Catalyst, ProPickCandidate, ProPickRun
from app.models.propick_review import PropickReview
from app.services import brain_pro_picks_tool as tool
from app.services.brain_pro_picks_tool import answer_propicks_why_question
from app.services.chat_service import ChatService


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(
            Company(
                ticker="ASTS",
                name="AST SpaceMobile",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.add(
            Company(
                ticker="MSFT",
                name="Microsoft",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


def _company(db, ticker="ASTS"):
    return db.query(Company).filter(Company.ticker == ticker).one()


def _run(db, status="completed", as_of=None, tenant=1):
    row = ProPickRun(
        tenant_id=tenant,
        as_of=as_of or datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
        status=status,
        funnel_version="propicks-funnel-v1",
        universe_size=100,
        passed_count=2,
        top_n=20,
        params={},
    )
    prev = db.info.get("tenant_id")
    if tenant != prev:
        db.info["tenant_id"] = tenant
    db.add(row)
    db.commit()
    if tenant != prev:
        db.info["tenant_id"] = prev
    return row


def _candidate(db, run, company, passed=True, score=87.3, rank=1, gates=None, metrics=None, tenant=1):
    prev = db.info.get("tenant_id")
    if tenant != prev:
        db.info["tenant_id"] = tenant
    row = ProPickCandidate(
        tenant_id=tenant,
        run_id=run.id,
        company_id=company.id,
        passed=passed,
        rank=rank,
        score=score,
        failed_gates=list(gates or []),
        metrics=dict(
            metrics
            if metrics is not None
            else {
                "roic": 0.156,
                "wacc": 0.081,
                "net_debt_to_ebitda": 1.2,
                "quality_moat_score_v2": 74.0,
                "momentum_12m": None,
            }
        ),
        coverage={},
    )
    db.add(row)
    db.commit()
    if tenant != prev:
        db.info["tenant_id"] = prev
    return row


def _full_cross(db, company):
    db.add(
        Catalyst(
            tenant_id=1,
            company_id=company.id,
            title="Resultados Q4",
            catalyst_type="earnings",
            status="open",
            due_date=date(2027, 2, 10),
            materiality_score=7,
        )
    )
    db.add(
        AnalystConsensusSnapshot(
            tenant_id=1,
            company_id=company.id,
            period=date(2026, 12, 1),
            strong_buy=3,
            buy=5,
            hold=2,
            sell=0,
            strong_sell=1,
        )
    )
    db.add(
        AnalystNote(
            tenant_id=1,
            company_id=company.id,
            ticker=company.ticker,
            firm="Firma X",
            firm_key="firma-x",
            note_date=date(2026, 11, 20),
            action="reiterate",
            rating_new="buy",
            key_arguments=[],
            source_type="press",
            verification="verificado",
            dedupe_key="k1",
        )
    )
    db.add(
        PropickReview(
            tenant_id=1,
            reviewed_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            ticker=company.ticker,
            decision="keep",
            confidence=0.7,
            base_score=87.3,
            verdict={},
        )
    )
    db.commit()


# --- routing ---------------------------------------------------------------


def test_sin_palabra_propicks_devuelve_none(db):
    assert answer_propicks_why_question(db, "dame el precio de ASTS") is None


def test_concepto_devuelve_none(db):
    assert answer_propicks_why_question(db, "¿qué es ProPicks?") is None
    assert answer_propicks_why_question(db, "what is ProPicks?") is None


def test_concepto_con_compania_devuelve_none(db):
    # La guarda de concepto no puede depender de que no haya compañía.
    assert answer_propicks_why_question(db, "¿qué es ProPicks? ¿Por qué salió ASTS?") is None


def test_sin_compania_devuelve_none(db):
    # Sin compañía la pregunta es de la respuesta general de ProPicks.
    assert answer_propicks_why_question(db, "¿qué salió en ProPicks este mes?") is None


def test_dos_companias_devuelve_none(db):
    assert answer_propicks_why_question(db, "¿por qué salieron ASTS y MSFT en ProPicks?") is None


def test_pro_con_espacio_enruta(db):
    run = _run(db)
    _candidate(db, run, _company(db))
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en Pro Picks?")
    assert resp is not None and resp.llm_trace["path"] == "propicks_why"


# --- candidato -------------------------------------------------------------


def test_sin_run_completado_hueco_declarado(db):
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert resp is not None
    assert "ningún run de ProPicks completado" in resp.answer
    assert resp.insufficient_data is True


def test_run_en_curso_se_declara_y_no_se_mezcla(db):
    _run(db, status="running", as_of=datetime(2026, 12, 5, 8, 0, tzinfo=UTC))
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "ningún run de ProPicks completado" in resp.answer
    assert "running" in resp.answer  # el run en curso se declara


def test_run_en_curso_con_completado_previo_muestra_el_completado(db):
    run = _run(db, as_of=datetime(2026, 11, 1, 8, 0, tzinfo=UTC))
    _candidate(db, run, _company(db))
    _run(db, status="running", as_of=datetime(2026, 12, 5, 8, 0, tzinfo=UTC))
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "pasó todos los gates" in resp.answer
    assert "running" in resp.answer


def test_candidato_ausente_hueco_declarado(db):
    _run(db)
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "no aparece evaluada" in resp.answer
    assert "no invento el motivo" in resp.answer


def test_paso_el_funnel(db):
    run = _run(db)
    _candidate(db, run, _company(db))
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "pasó todos los gates" in resp.answer
    assert "puesto #1" in resp.answer
    assert "score 87,3" in resp.answer
    # Métricas guardadas, con su formato: ratio en %, deuda como múltiplo.
    assert "ROIC 15,6%" in resp.answer
    assert "deuda neta/EBITDA 1,20x" in resp.answer
    assert "moat v2 74" in resp.answer
    # La métrica None no se muestra.
    assert "momentum" not in resp.answer
    assert "no una recomendación de compra" in resp.answer
    assert {s["kind"] for s in resp.sources} >= {"propick_run", "propick_candidate"}


def test_pasado_sin_rank_no_entro_en_el_top_n(db):
    # passed=True con rank=None (fuera del top N o sin score) NO «salió».
    run = _run(db)
    _candidate(db, run, _company(db), score=None, rank=None)
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "pasó el funnel pero no entró en el top N (top_n=20)" in resp.answer
    assert "pasó todos los gates" not in resp.answer


def test_score_ausente_nd_con_rank(db):
    run = _run(db)
    _candidate(db, run, _company(db), score=None, rank=3)
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "puesto #3, score N/D" in resp.answer


def test_no_paso_gates_traducidos(db):
    run = _run(db)
    _candidate(
        db,
        run,
        _company(db),
        passed=False,
        score=None,
        rank=None,
        gates=[
            "coverage:5/8",
            "consistency_data:2y",
            "consistency:2/5",
            "leverage:3.10",
            "quality_gate:missing",
            "roic:0.050<=wacc:0.081",
            "cfroi:0.040<=wacc:0.081",
            "clase_duplicada:GOOG",
        ],
    )
    resp = answer_propicks_why_question(db, "¿por qué no salió GOOGL en ProPicks?")
    # GOOGL no está en el catálogo del fixture: usamos ASTS como nombrada.
    resp = answer_propicks_why_question(db, "¿por qué no salió ASTS en ProPicks?")
    assert "NO pasó el funnel" in resp.answer
    assert "cobertura de métricas insuficiente (5/8 presentes)" in resp.answer
    assert "historial de beneficios insuficiente (2 años con dato)" in resp.answer
    assert "beneficios positivos solo en 2 de 5 años" in resp.answer
    assert "apalancamiento por encima del máximo del funnel (3.10x)" in resp.answer
    assert "gate de calidad sin datos suficientes" in resp.answer
    assert "ROIC por debajo del WACC" in resp.answer
    assert "CFROI por debajo del WACC" in resp.answer
    assert "clase duplicada: se quedó la clase GOOG" in resp.answer


def test_no_paso_sin_gates_registrados(db):
    run = _run(db)
    _candidate(db, run, _company(db), passed=False, score=None, rank=None, gates=[])
    resp = answer_propicks_why_question(db, "¿por qué no salió ASTS en ProPicks?")
    assert "NO pasó el funnel; sin gates registrados" in resp.answer
    assert "Gates fallados:" not in resp.answer


def test_gate_desconocido_se_muestra_crudo(db):
    run = _run(db)
    _candidate(db, run, _company(db), passed=False, score=None, rank=None, gates=["gate_futuro:xyz"])
    resp = answer_propicks_why_question(db, "¿por qué no salió ASTS en ProPicks?")
    assert "gate_futuro:xyz" in resp.answer


# --- cruce -----------------------------------------------------------------


def test_cruce_completo(db):
    company = _company(db)
    run = _run(db)
    _candidate(db, run, company)
    _full_cross(db, company)
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "Resultados Q4" in resp.answer and "10/02/2027" in resp.answer
    assert "Consenso guardado (finnhub, 12/2026)" in resp.answer
    assert "3 compra fuerte" in resp.answer and "1 venta fuerte" in resp.answer
    assert "Firma X, reiterate, rating buy (20/11/2026)" in resp.answer
    assert "Revisión IA" in resp.answer and "la mantiene" in resp.answer
    assert "confianza 70%" in resp.answer


def test_cruce_ausencias_declaradas(db):
    run = _run(db)
    _candidate(db, run, _company(db))
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "Sin catalizadores abiertos guardados" in resp.answer
    assert "Sin consenso de analistas guardado" in resp.answer
    assert "Sin notas de analista guardadas" in resp.answer
    assert "Sin revisión IA guardada" in resp.answer
    assert "estado guardado a fecha de hoy" in resp.answer
    assert "no el de la fecha del run" in resp.answer


def test_revision_veto(db):
    company = _company(db)
    run = _run(db)
    _candidate(db, run, company)
    db.add(
        PropickReview(
            tenant_id=1,
            reviewed_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            ticker=company.ticker,
            decision="veto",
            confidence=0.35,
            base_score=50.0,
            verdict={},
        )
    )
    db.commit()
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "la veta" in resp.answer and "35%" in resp.answer


def test_no_mezcla_otro_tenant(db):
    company = _company(db)
    run2 = _run(db, tenant=2)
    _candidate(db, run2, company, tenant=2)
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    # El run del tenant 2 no existe para el tenant 1: hueco declarado.
    assert "ningún run de ProPicks completado" in resp.answer


# --- inglés ----------------------------------------------------------------


def test_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    run = _run(db)
    _candidate(db, run, _company(db))
    resp = answer_propicks_why_question(db, "why did ASTS make ProPicks?")
    assert "passed every gate" in resp.answer
    assert "rank #1" in resp.answer
    assert "score 87.3" in resp.answer  # EN: punto decimal
    assert "ROIC 15.6%" in resp.answer
    assert "not a buy recommendation" in resp.answer


def test_ingles_pasado_sin_rank_top_n(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    run = _run(db)
    _candidate(db, run, _company(db), score=None, rank=None)
    resp = answer_propicks_why_question(db, "why did ASTS make ProPicks?")
    assert "did not make the top N (top_n=20)" in resp.answer


# --- wiring en el chat -----------------------------------------------------


def _chat(db, question):
    return asyncio.run(ChatService(_LLMCaido()).answer(db, question, "portfolio", None, use_jev=False))


def test_wiring_chat_sin_llm(db):
    run = _run(db)
    _candidate(db, run, _company(db))
    resp = _chat(db, "¿por qué salió ASTS en ProPicks?")
    assert resp.llm_trace["path"] == "propicks_why"
    assert "pasó todos los gates" in resp.answer


def test_wiring_general_propicks_sigue_siendo_la_general(db):
    # Sin compañía nombrada, la respuesta general de ProPicks no se ve tapada.
    _run(db)
    resp = _chat(db, "¿qué salió en ProPicks este mes?")
    assert resp.llm_trace["path"] == "propicks"


def test_wiring_excepcion_hace_rollback(db, monkeypatch):
    """Convención hermana: sesión sucia + conteo de rollbacks + la fila sucia
    no se cuela + la sesión sigue sirviendo otra pregunta."""
    run = _run(db)
    _candidate(db, run, _company(db))
    rollbacks = []
    original_rollback = db.rollback
    monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), original_rollback()))

    original = tool.answer_propicks_why_question

    def broken(db_session, text, page_company=None):
        db_session.add(
            Company(
                ticker="DIRTY",
                name="DIRTY",
                exchange="X",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        db_session.execute("SELECT * FROM tabla_que_no_existe")
        return original(db_session, text)

    monkeypatch.setattr(tool, "answer_propicks_why_question", broken)
    resp = _chat(db, "¿por qué salió ASTS en ProPicks?")
    assert resp is not None and resp.answer
    assert rollbacks, "el wiring debe hacer rollback cuando el tool rompe la sesión"
    assert db.query(Company).filter(Company.ticker == "DIRTY").count() == 0

    monkeypatch.undo()  # devolver el tool real antes de la segunda pregunta
    resp2 = _chat(db, "¿por qué salió ASTS en ProPicks?")
    assert "pasó todos los gates" in resp2.answer


# --- filtros (mutantes A5) ---------------------------------------------------


def test_candidato_de_otro_run_no_se_lee(db):
    # Run completado viejo con candidato; run completado NUEVO sin ella.
    viejo = _run(db, as_of=datetime(2026, 10, 1, 8, 0, tzinfo=UTC))
    _candidate(db, viejo, _company(db))
    _run(db, as_of=datetime(2026, 12, 1, 8, 0, tzinfo=UTC))
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "no aparece evaluada" in resp.answer
    assert "pasó todos los gates" not in resp.answer


def test_candidato_de_otra_compania_no_se_lee(db):
    run = _run(db)
    _candidate(db, run, _company(db, "MSFT"))
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "no aparece evaluada" in resp.answer


def test_cruce_otro_tenant_invisible(db):
    # Las queries llevan tenant_filters (tenant de sesión): todo lo del
    # tenant 2 queda fuera y cada bloque declara su ausencia.
    company = _company(db)
    run = _run(db)
    _candidate(db, run, company)
    db.info["tenant_id"] = 2
    db.add(
        Catalyst(
            tenant_id=2,
            company_id=company.id,
            title="Cat ajeno",
            catalyst_type="earnings",
            status="open",
            materiality_score=5,
        )
    )
    db.add(AnalystConsensusSnapshot(tenant_id=2, company_id=company.id, period=date(2026, 12, 1), buy=9))
    db.add(
        AnalystNote(
            tenant_id=2,
            company_id=company.id,
            ticker=company.ticker,
            firm="Ajena",
            firm_key="ajena",
            note_date=date(2026, 11, 1),
            action="reiterate",
            key_arguments=[],
            source_type="press",
            verification="verificado",
            dedupe_key="k-ajena",
        )
    )
    db.add(
        PropickReview(
            tenant_id=2,
            reviewed_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            ticker=company.ticker,
            decision="keep",
            confidence=0.9,
            base_score=80.0,
            verdict={},
        )
    )
    db.commit()
    db.info["tenant_id"] = 1
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "Cat ajeno" not in resp.answer
    assert "Sin catalizadores abiertos guardados" in resp.answer
    assert "Sin consenso de analistas guardado" in resp.answer
    assert "Sin notas de analista guardadas" in resp.answer
    assert "Sin revisión IA guardada" in resp.answer


def test_catalizador_cerrado_no_se_lista(db):
    company = _company(db)
    run = _run(db)
    _candidate(db, run, company)
    db.add(
        Catalyst(
            tenant_id=1,
            company_id=company.id,
            title="Cat cerrado",
            catalyst_type="earnings",
            status="closed",
            materiality_score=5,
        )
    )
    db.commit()
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "Cat cerrado" not in resp.answer
    assert "Sin catalizadores abiertos guardados" in resp.answer


def test_consenso_y_nota_de_otra_compania_no_se_leen(db):
    company = _company(db)
    msft = _company(db, "MSFT")
    run = _run(db)
    _candidate(db, run, company)
    db.add(AnalystConsensusSnapshot(tenant_id=1, company_id=msft.id, period=date(2026, 12, 1), strong_buy=9))
    db.add(
        AnalystNote(
            tenant_id=1,
            company_id=msft.id,
            ticker="MSFT",
            firm="Firma MSFT",
            firm_key="firma-msft",
            note_date=date(2026, 11, 1),
            action="upgrade",
            key_arguments=[],
            source_type="press",
            verification="verificado",
            dedupe_key="k-msft",
        )
    )
    db.commit()
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "Firma MSFT" not in resp.answer
    assert "9 compra fuerte" not in resp.answer
    assert "Sin consenso de analistas guardado" in resp.answer
    assert "Sin notas de analista guardadas" in resp.answer


def test_revision_de_otro_ticker_no_se_lee(db):
    company = _company(db)
    run = _run(db)
    _candidate(db, run, company)
    db.add(
        PropickReview(
            tenant_id=1,
            reviewed_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            ticker="MSFT",
            decision="keep",
            confidence=0.9,
            base_score=80.0,
            verdict={},
        )
    )
    db.commit()
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "Sin revisión IA guardada" in resp.answer


def test_rank_no_entra_en_metricas(db):
    run = _run(db)
    _candidate(db, run, _company(db), metrics={"rank": 1.0, "roic": 0.15})
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    metricas = next(l for l in resp.answer.splitlines() if l.startswith("Métricas guardadas"))
    assert "rank" not in metricas
    assert "ROIC" in metricas


def test_maximo_seis_metricas(db):
    run = _run(db)
    _candidate(
        db,
        run,
        _company(db),
        metrics={
            "roic": 0.1,
            "cfroi_approx": 0.1,
            "wacc": 0.08,
            "roe_5y": 0.12,
            "fcf_margin_5y": 0.2,
            "revenue_cagr": 0.05,
            "momentum_12m": 0.3,
            "quality_moat_score_v2": 70.0,
        },
    )
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    metricas = next(l for l in resp.answer.splitlines() if l.startswith("Métricas guardadas"))
    assert metricas.count("%") + metricas.count("moat") == 6  # 8 métricas -> 6


def test_maximo_tres_catalizadores(db):
    company = _company(db)
    run = _run(db)
    _candidate(db, run, company)
    for i in range(4):
        db.add(
            Catalyst(
                tenant_id=1,
                company_id=company.id,
                title=f"Cat {i}",
                catalyst_type="earnings",
                status="open",
                due_date=date(2027, 1, 10 + i),
                materiality_score=5,
            )
        )
    db.commit()
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "Cat 0" in resp.answer and "Cat 2" in resp.answer
    assert "Cat 3" not in resp.answer
    assert "…" in resp.answer


def test_revision_decision_desconocida_cruda(db):
    company = _company(db)
    run = _run(db)
    _candidate(db, run, company)
    db.add(
        PropickReview(
            tenant_id=1,
            reviewed_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            ticker=company.ticker,
            decision="revisar_manual",
            confidence=0.5,
            base_score=60.0,
            verdict={},
        )
    )
    db.commit()
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "revisar_manual" in resp.answer
    assert "la mantiene" not in resp.answer and "la veta" not in resp.answer


def test_confidence_segun_haya_run(db):
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert resp.confidence == 0.2 and resp.insufficient_data is True
    run = _run(db)
    _candidate(db, run, _company(db))
    resp2 = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert resp2.confidence == 0.85 and resp2.insufficient_data is False


def test_factor_pct_como_percentil(db):
    run = _run(db)
    _candidate(db, run, _company(db), metrics={"factor_quality_pct": 0.8, "factor_value_pct": 0.2})
    resp = answer_propicks_why_question(db, "¿por qué salió ASTS en ProPicks?")
    assert "percentil de calidad (observacional, no puntúa) 80" in resp.answer
    assert "percentil de valor (observacional, no puntúa) 20" in resp.answer
