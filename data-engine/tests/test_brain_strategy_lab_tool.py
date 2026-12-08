"""Veredictos del Strategy Lab en el Cerebro (PR-B): solo lo guardado.

El DSR ausente se declara N/D; los avisos del motor salen verbatim (umbrales
sin calibrar); sin estrategia nombrada y varias guardadas, se pide el nombre
en vez de adivinar.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services import brain_strategy_lab_tool as tool
from app.services.brain_strategy_lab_tool import answer_strategy_lab_question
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
        yield session


_SEQ = [0]


def _verdict(db, tenant=1, **over):
    _SEQ[0] += 1
    row = StrategyLabVerdict(
        tenant_id=tenant,
        run_key=over.get("run_key", f"run-{_SEQ[0]}"),
        strategy_key=over.get("strategy_key", "mom-12-1"),
        as_of=over.get("as_of", datetime(2026, 12, 5, tzinfo=UTC)),
        n_trials=over.get("n_trials", 12),
        n_obs=over.get("n_obs", 500),
        sr_periodo=over.get("sr_periodo", 0.08),
        sr0_periodo=over.get("sr0_periodo", 0.05),
        dsr=over.get("dsr", 0.97),
        veredicto=over.get("veredicto", "sin_senal_de_overfitting_detectada"),
        estado=over.get("estado", "ok"),
        avisos=over.get("avisos", ["Umbrales del veredicto sin calibrar con datos."]),
        raw=over.get("raw", {}),
        dedupe_key=over.get("dedupe_key", f"dk-{_SEQ[0]}"),
    )
    prev = db.info.get("tenant_id")
    if tenant != prev:
        db.info["tenant_id"] = tenant
    db.add(row)
    db.commit()
    if tenant != prev:
        db.info["tenant_id"] = prev
    return row


# --- routing ---------------------------------------------------------------


def test_sin_palabra_lab_devuelve_none(db):
    assert answer_strategy_lab_question(db, "dame el precio de ASTS") is None


def test_concepto_devuelve_none(db):
    assert answer_strategy_lab_question(db, "¿qué es el DSR?") is None
    assert answer_strategy_lab_question(db, "what is overfitting?") is None


def test_backtest_enruta(db):
    _verdict(db)
    resp = answer_strategy_lab_question(db, "¿cómo salió el backtest?")
    assert resp is not None and resp.llm_trace["path"] == "strategy_lab"


# --- contenido -------------------------------------------------------------


def test_veredicto_traducido_con_dsr_y_fecha(db):
    _verdict(db)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.confidence == 0.85
    assert "sin señal de overfitting detectada" in resp.answer
    assert "0.97" in resp.answer
    assert "05/12/2026" in resp.answer
    assert "12 pruebas" in resp.answer


def test_avisos_verbatim(db):
    _verdict(db)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "Umbrales del veredicto sin calibrar con datos." in resp.answer


def test_fecha_ausente_nd(db):
    _verdict(db, as_of=None)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "(N/D)" in resp.answer


def test_dsr_ausente_nd(db):
    _verdict(db, dsr=None, veredicto="no_calculable", estado="muestra_insuficiente")
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "N/D" in resp.answer
    assert "no calculable" in resp.answer
    assert "0" not in resp.answer.split("DSR")[1].split("\n")[0]


def test_veredicto_desconocido_no_se_traduce(db):
    _verdict(db, veredicto=None, estado="formula_no_definida")
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert "no lo traduzco" in resp.answer
    assert "formula_no_definida" in resp.answer


def test_estrategia_nombrada(db):
    _verdict(db, strategy_key="mom-12-1", dedupe_key="dk-a")
    _verdict(
        db, strategy_key="rsi-2", dedupe_key="dk-b", dsr=0.3, veredicto="probablemente_ajustado_al_pasado"
    )
    resp = answer_strategy_lab_question(db, "¿qué tal la estrategia rsi-2 en el laboratorio?")
    assert "rsi-2" in resp.answer
    assert "probablemente ajustado al pasado" in resp.answer


def test_varias_sin_nombre_pide_nombre(db):
    _verdict(db, strategy_key="mom-12-1", dedupe_key="dk-a")
    _verdict(db, strategy_key="rsi-2", dedupe_key="dk-b")
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.insufficient_data is True
    assert "nómbrala" in resp.answer
    assert "mom-12-1" in resp.answer and "rsi-2" in resp.answer


def test_sin_filas_hueco(db):
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.insufficient_data is True and resp.confidence == 0.2
    assert "hueco declarado" in resp.answer


def test_no_mezcla_otro_tenant(db):
    _verdict(db, tenant=2)
    resp = answer_strategy_lab_question(db, "¿hay overfitting en mi estrategia?")
    assert resp.insufficient_data is True


def test_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _verdict(db)
    resp = answer_strategy_lab_question(db, "is my backtest overfitted?")
    assert "no overfitting signal detected" in resp.answer
    assert "12 trials" in resp.answer


def test_ingles_hueco_sin_ingest(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    resp = answer_strategy_lab_question(db, "is my backtest overfitted?")
    assert "gap declared" in resp.answer
    assert "ingest" not in resp.answer


# --- wiring ----------------------------------------------------------------


def _chat(db, q):
    return asyncio.run(ChatService(_LLMCaido()).answer(db, q, "portfolio", None, use_jev=False))


def test_wiring_chat_sin_llm(db):
    _verdict(db)
    resp = _chat(db, "¿hay overfitting en mi estrategia?")
    assert "sin señal de overfitting detectada" in resp.answer


def test_wiring_excepcion_hace_rollback(db, monkeypatch):
    """Convención hermana: sesión sucia + conteo de rollbacks + la fila sucia
    no se cuela + la sesión sigue sirviendo otra pregunta."""
    from app.models import Company

    _verdict(db)
    rollbacks = []
    original_rollback = db.rollback
    monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), original_rollback()))

    def boom(db_, q):
        db_.add(
            Company(
                ticker="DIRTY",
                name="DIRTY",
                exchange="X",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(tool, "answer_strategy_lab_question", boom)
    resp = _chat(db, "¿hay overfitting en mi estrategia?")
    assert resp is not None and resp.answer
    assert rollbacks, "el wiring debe hacer rollback cuando el tool rompe la sesión"
    assert db.query(Company).filter(Company.ticker == "DIRTY").count() == 0

    monkeypatch.undo()  # devolver el tool real antes de la segunda pregunta
    resp2 = _chat(db, "¿hay overfitting en mi estrategia?")
    assert resp2 is not None and resp2.answer
