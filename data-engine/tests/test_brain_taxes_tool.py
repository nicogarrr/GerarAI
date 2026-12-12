"""Informe de renta en el Cerebro (PR-E): solo el informe guardado.

Cifra ausente = N/D (nunca 0); huella distinta = DESACTUALIZADO declarado;
estimado siempre, nunca la declaración presentada; año sin informe = hueco.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, TaxReport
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
    assert resp is not None and resp.confidence == 0
    assert "Renta 2025" in resp.answer
    assert "120,5 EUR" in resp.answer
    assert "18,07 EUR" in resp.answer
    assert "340 EUR" in resp.answer
    assert "460,5 EUR" in resp.answer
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


def test_fecha_generacion_ausente_nd(db):
    # generated_at es NOT NULL en el modelo; el None defensivo se prueba sin
    # tocar BD: el identity map devuelve la misma instancia parcheada.
    row = _report(db)
    row.generated_at = None  # sin commit: la columna es NOT NULL
    with db.no_autoflush:  # el None no se flushea: solo se prueba la lectura
        resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert "generado el N/D" in resp.answer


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


def test_ano_sin_informe_devuelve_none(db):
    # Sin informe guardado la pregunta es del flujo fiscal previo (cálculo
    # en vivo); este tool no estrena hueco donde ya había respuesta.
    _report(db, year=2025)
    assert answer_taxes_question(db, "¿cómo va mi renta 2023?") is None


def test_sin_informes_devuelve_none(db):
    assert answer_taxes_question(db, "¿cómo va mi renta?") is None


def test_no_mezcla_otro_tenant(db):
    _report(db, tenant=2)
    assert answer_taxes_question(db, "¿cómo va mi renta?") is None


def test_ingles(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    _report(db)
    resp = answer_taxes_question(db, "how is my 2025 tax report?")
    assert "Tax report 2025" in resp.answer
    assert "estimated net taxable base 460.5 EUR" in resp.answer
    assert "not a filed return" in resp.answer


def test_ingles_sin_informe_devuelve_none(db, monkeypatch):
    monkeypatch.setattr(tool, "_english", lambda: True)
    assert answer_taxes_question(db, "how is my tax report?") is None


# --- wiring ----------------------------------------------------------------


def _chat(db, q):
    return asyncio.run(ChatService(_LLMCaido()).answer(db, q, "portfolio", None, use_jev=False))


def test_wiring_chat_sin_llm(db):
    _report(db)
    resp = _chat(db, "¿cómo va mi renta 2025?")
    assert "Renta 2025" in resp.answer


def test_wiring_excepcion_hace_rollback_con_sesion_sucia(db, monkeypatch):
    def boom(db_, q):
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(tool, "answer_taxes_question", boom)
    rollbacks = []
    original_rollback = db.rollback
    monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), original_rollback()))
    db.add(
        Company(
            ticker="DIRTY",
            name="Dirty Co",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    resp = _chat(db, "¿cómo va mi renta?")
    assert resp is not None and resp.answer
    assert rollbacks, "el wiring no hizo rollback"
    assert db.query(Company).filter_by(ticker="DIRTY").count() == 0
    monkeypatch.undo()  # recupera el tool real; la sesion debe seguir sirviendo
    _report(db)
    resp2 = _chat(db, "¿cómo va mi renta 2025?")
    assert "Renta 2025" in resp2.answer
    assert resp2.llm_trace["path"] == "taxes"


# --- informe real del POST de /taxes ---------------------------------------


def test_tool_rechaza_pregunta_no_fiscal(db):
    # El guard del tool es segunda capa tras el wiring: sin su regex una
    # pregunta no fiscal que llamara al tool por error devolveria el informe.
    _report(db)
    assert answer_taxes_question(db, "¿cómo funciona ProPicks?") is None


def test_informe_real_del_post_de_taxes(db):
    """El informe lo genera el camino POST (regenerate_report) y el tool lo lee:
    las cifras de la respuesta son las del resumen persistido, no inventadas."""
    from datetime import date as _date
    from decimal import Decimal

    from app.models import Portfolio, Transaction
    from app.services.tax_report_service import TaxReportService

    db.add(Portfolio(name="P", base_currency="EUR", is_default=True))
    db.flush()
    company = Company(
        ticker="AAA",
        name="AAA",
        exchange="XETRA",
        currency="EUR",
        company_type="holding",
        valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    db.add(
        Transaction(
            portfolio_id=db.query(Portfolio).one().id,
            company_id=company.id,
            trade_date=_date(2025, 3, 15),
            action="fee",
            quantity=Decimal("1"),
            price=Decimal("-3"),
            fees=Decimal("0"),
            currency="EUR",
            external_id="fee-1",
            raw_payload={},
        )
    )
    db.commit()
    data = TaxReportService().regenerate_report(db, 2025)
    assert data["persisted"] is True

    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert resp is not None and resp.llm_trace["path"] == "taxes"
    row = db.query(TaxReport).one()
    esperados = {
        row.summary.get("total_dividends_base"),
        row.summary.get("total_withholding_base"),
    }
    for valor in esperados:
        if valor is None:
            continue
        texto = f"{float(valor):,.2f}".rstrip("0").rstrip(".")
        texto_es = texto.replace(",", " ").replace(".", ",").replace(" ", ".")
        assert f"{texto_es} EUR" in resp.answer
    # Y por el chat completo, el informe guardado gana al flujo en vivo.
    resp2 = _chat(db, "¿cómo va mi renta 2025?")
    assert resp2.llm_trace["path"] == "taxes"


def test_detalle_persistido_se_declara_sin_recalcular(db):
    summary = dict(
        _SUMMARY,
        total_blocked_loss_base=75.0,
        wash_sale_window_open=["ASTS"],
        unclassified_rows=[{"ticker": "XYZ"}, {"ticker": "ABC"}],
        over_sell=["QQQ"],
        cost_unknown=[],
        missing_fx=["1234.HK"],
    )
    _report(db, summary=summary, manual=True)
    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert resp is not None
    assert "pérdida bloqueada por la regla de los dos meses 75 EUR" in resp.answer
    assert "ventana de dos meses aún abierta en ASTS" in resp.answer
    assert "2 fila(s) sin clasificar" in resp.answer
    assert "valores con ventas de más: QQQ" in resp.answer
    assert "valores sin tipo de cambio: 1234.HK" in resp.answer
    assert "coste desconocido" not in resp.answer


def test_informe_viejo_sin_detalle_no_inventa_ceros(db):
    _report(db)
    resp = answer_taxes_question(db, "¿cómo va mi renta 2025?")
    assert resp is not None
    assert "Detalle:" not in resp.answer
