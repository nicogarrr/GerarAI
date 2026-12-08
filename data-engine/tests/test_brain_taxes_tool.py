"""Informe de renta en el Cerebro (PR-E): solo el informe guardado.

Cifra ausente = N/D (nunca 0); huella distinta = DESACTUALIZADO declarado;
estimado siempre, nunca la declaración presentada; año sin informe = hueco.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, TaxReport
from app.services import brain_taxes_tool as tool
from app.services.brain_taxes_tool import answer_taxes_question
from app.services.chat_service import ChatService
from app.services.tax_report_fingerprint import data_fingerprint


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


_SUMMARY = {
    "base_currency": "EUR",
    "total_dividends_base": 120.5,
    "total_withholding_base": 18.07,
    "total_realized_gain_base": 340.0,
    "net_taxable_base": 460.5,
}


def _report(db, year=2025, tenant=1, summary=None, stale=False, manual=False):
    row = TaxReport(
        tenant_id=tenant,
        fiscal_year=year,
        base_currency="EUR",
        summary=dict(summary if summary is not None else _SUMMARY, manual_review=manual),
        dividends=[],
        realized=[],
        misc=[],
        data_fingerprint={},
        generated_at=datetime(2026, 11, 30, 10, 0, tzinfo=UTC),
    )
    prev = db.info.get("tenant_id")
    if tenant != prev:
        db.info["tenant_id"] = tenant
    db.add(row)
    db.commit()
    if not stale:
        row.data_fingerprint = data_fingerprint(db, year)
        db.commit()
    if tenant != prev:
        db.info["tenant_id"] = prev
    return row


# --- routing ---------------------------------------------------------------


def test_sin_palabra_fiscal_devuelve_none(db):
    assert answer_taxes_question(db, "dame el precio de ASTS") is None


def test_concepto_devuelve_none(db):
    assert answer_taxes_question(db, "¿qué es el IRPF?") is None
    assert answer_taxes_question(db, "what is the modelo 720?") is None


# --- contenido -------------------------------------------------------------


def test_resumen_con_cifras_y_fecha(db):
    _report(db)
    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert resp is not None and resp.confidence == 0.85
    assert "Renta 2025" in resp.answer
    assert "120.5 EUR" in resp.answer
    assert "18.07 EUR" in resp.answer
    assert "340 EUR" in resp.answer
    assert "460.5 EUR" in resp.answer
    assert "30/11/2026" in resp.answer
    assert "DESACTUALIZADO" not in resp.answer


def test_estimado_declarado(db):
    _report(db)
    resp = answer_taxes_question(db, "¿cómo va mi renta?")
    assert "no es la declaración presentada" in resp.answer


def test_desactualizado_declarado(db):
    _report(db, stale=True)
    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert "DESACTUALIZADO" in resp.answer
    assert "Regenéralo" in resp.answer


def test_cifra_ausente_nd(db):
    _report(db, summary=dict(_SUMMARY, net_taxable_base=None))
    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert "base neta estimada N/D" in resp.answer


def test_divisa_ausente_nd(db):
    summary = {k: v for k, v in _SUMMARY.items() if k != "base_currency"}
    row = _report(db, summary=summary)
    row.base_currency = ""
    db.commit()
    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert "(divisa N/D)" in resp.answer


def test_revision_manual_declarada(db):
    _report(db, manual=True)
    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert "revisión manual" in resp.answer


def test_ultimo_ejercicio_por_defecto(db):
    _report(db, year=2024)
    _report(db, year=2025)
    resp = answer_taxes_question(db, "¿cómo van mis impuestos?")
    assert "Renta 2025" in resp.answer


def test_ano_sin_informe_hueco(db):
    _report(db, year=2025)
    resp = answer_taxes_question(db, "¿cómo va mi renta 2023?")
    assert resp.insufficient_data is True and resp.confidence == 0.2
    assert "2023" in resp.answer and "hueco declarado" in resp.answer


def test_sin_informes_hueco(db):
    resp = answer_taxes_question(db, "¿cómo va mi renta?")
    assert resp.insufficient_data is True
    assert "/taxes" in resp.answer


def test_no_mezcla_otro_tenant(db):
    _report(db, tenant=2)
    resp = answer_taxes_question(db, "¿cómo va mi renta?")
    assert resp.insufficient_data is True


def test_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _report(db)
    resp = answer_taxes_question(db, "how is my 2025 tax report?")
    assert "Tax report 2025" in resp.answer
    assert "estimated net taxable base 460.5 EUR" in resp.answer
    assert "not a filed return" in resp.answer


def test_ingles_hueco_sin_ingest(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    resp = answer_taxes_question(db, "how is my tax report?")
    assert "gap declared" in resp.answer
    assert "ingest" not in resp.answer


# --- wiring ----------------------------------------------------------------


def _chat(db, q):
    return asyncio.run(ChatService(_LLMCaido()).answer(db, q, "portfolio", None, use_jev=False))


def test_wiring_chat_sin_llm(db):
    _report(db)
    resp = _chat(db, "¿cómo va mi renta 2025?")
    assert "Renta 2025" in resp.answer


def test_wiring_excepcion_hace_rollback(db, monkeypatch):
    def boom(db_, q):
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(tool, "answer_taxes_question", boom)
    resp = _chat(db, "¿cómo va mi renta?")
    assert resp is not None and resp.answer
