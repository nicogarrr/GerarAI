"""Herramienta de promesas del Cerebro: lectura determinista de ManagementPromise.

La pregunta es la real del probing en prod: «¿qué promesas ha hecho el CEO
de ASTS?» caía a una respuesta genérica del LLM. Con esta herramienta la
respuesta son las promesas guardadas (claims de calls reconciliadas), con
fecha, periodo, estado y cifras; sin promesas, el hueco se declara y no se
inventa.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Company, ManagementPromise
from app.models.entities import Base
from app.services import brain_promises_tools
from app.services.brain_promises_tools import answer_promises_question


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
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
        session.commit()
        yield session


def _company(db) -> Company:
    return db.scalars(select(Company).where(Company.ticker == "ASTS")).one()


def _promise(
    db,
    company,
    *,
    days_ago=30,
    status="met",
    promise="Lanzar cinco satélites comerciales",
    period="2025",
    metric=None,
    target=None,
    actual=None,
    unit=None,
    tenant="tenant-test",
):
    row = ManagementPromise(
        tenant_id=tenant,
        company_id=company.id,
        promise=promise,
        promise_date=date(2026, 12, 8) - timedelta(days=days_ago),
        expected_period=period,
        metric=metric,
        target_value=Decimal(str(target)) if target is not None else None,
        unit=unit,
        actual_value=Decimal(str(actual)) if actual is not None else None,
        status=status,
        evidence=[],
    )
    db.add(row)
    db.commit()
    return row


def test_pregunta_promesas_responde_las_guardadas(db):
    company = _company(db)
    _promise(db, company, days_ago=10, status="met", promise="Lanzar cinco satélites", period="2025")
    _promise(
        db,
        company,
        days_ago=200,
        status="missed",
        promise="Cobertura comercial en EE. UU.",
        period="2024",
        metric="ingresos",
        target=100,
        actual=40,
        unit="M$",
    )
    _promise(
        db, company, days_ago=5, status="open", promise="Servicio directo a móvil en 2026", period="2026"
    )
    response = answer_promises_question(db, "¿Qué promesas ha hecho el CEO de ASTS?")
    assert response is not None
    assert response.model == "deterministic"
    assert response.prompt_version == "brain-promises-v1"
    assert response.llm_trace == {"path": "promises", "provider_calls": 0, "generated": False}
    assert "3 promesas de la directiva registradas" in response.answer
    assert "1 cumplidas, 0 parcialmente cumplidas, 1 no cumplidas, 1 abiertas" in response.answer
    assert "Track record sobre las 2 ya resueltas: 50%" in response.answer
    assert "Lanzar cinco satélites" in response.answer
    assert "— cumplida." in response.answer
    assert "— no cumplida." in response.answer
    assert "— abierta, pendiente de verificar." in response.answer
    assert "objetivo 100,00 M$; real 40,00 M$" in response.answer
    assert "no es una recomendación de inversión" in response.answer
    assert len(response.sources) == 1
    assert response.sources[0]["type"] == "management_promises"


def test_orden_mas_reciente_primero(db):
    company = _company(db)
    _promise(db, company, days_ago=100, status="met", promise="Antigua")
    _promise(db, company, days_ago=1, status="open", promise="Reciente")
    response = answer_promises_question(db, "¿qué guidance dio ASTS?")
    assert response is not None
    assert response.answer.index("Reciente") < response.answer.index("Antigua")


def test_sin_promesas_declara_el_hueco(db):
    response = answer_promises_question(db, "¿Qué promesas ha hecho el CEO de ASTS?")
    assert response is not None
    assert response.insufficient_data is True
    assert "todavía no tengo promesas de la directiva registradas" in response.answer
    assert "No voy a inventarlas" in response.answer
    assert response.sources == []


def test_todas_abiertas_sin_track_record(db):
    company = _company(db)
    _promise(db, company, days_ago=3, status="open", promise="Pendiente una")
    response = answer_promises_question(db, "¿qué promesas hay de ASTS?")
    assert response is not None
    assert "Track record" not in response.answer
    assert "Ninguna está resuelta todavía" in response.answer


def test_pregunta_ajena_devuelve_none(db):
    assert answer_promises_question(db, "¿cómo está el mercado en general?") is None
    assert answer_promises_question(db, "¿a cuánto está el VIX?") is None


def test_concepto_no_lo_coge(db):
    assert answer_promises_question(db, "¿Qué es la guidance de una empresa?") is None


def test_sin_compania_devuelve_none(db):
    assert answer_promises_question(db, "¿qué promesas ha hecho el CEO?") is None


def test_dos_companias_devuelve_none(db):
    db.add(
        Company(
            ticker="KO",
            name="Coca-Cola",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    assert answer_promises_question(db, "¿qué promesas cumplieron ASTS y KO?") is None


def test_ticker_en_minuscula_resuelve(db):
    response = answer_promises_question(db, "¿qué promesas ha hecho el CEO de asts?")
    assert response is not None


def test_empresa_de_la_pagina_resuelve(db):
    company = _company(db)
    response = answer_promises_question(db, "¿cumplió la directiva lo que dijo?", page_company=company)
    assert response is not None
    assert "ASTS" in response.answer


def test_respuesta_en_ingles(db, monkeypatch):
    monkeypatch.setattr(brain_promises_tools, "_english", lambda: True)
    company = _company(db)
    _promise(db, company, days_ago=10, status="met", promise="Launch five satellites", period="2025")
    _promise(db, company, days_ago=5, status="open", promise="Direct-to-cell service", period="2026")
    response = answer_promises_question(db, "What promises has the ASTS CEO made?")
    assert response is not None
    assert "2 registered management promises (1 met, 0 partially met, 0 missed, 1 open)" in response.answer
    assert "— met." in response.answer
    assert "— open, pending verification." in response.answer
    assert "Track record on the 1 resolved ones: 100%" in response.answer
    assert "not investment advice" in response.answer


def test_sin_promesas_en_ingles(db, monkeypatch):
    monkeypatch.setattr(brain_promises_tools, "_english", lambda: True)
    response = answer_promises_question(db, "What promises has the ASTS CEO made?")
    assert response is not None
    assert response.insufficient_data is True
    assert "no management promises registered" in response.answer
    assert "won't invent any" in response.answer


def test_recorte_a_diez_lineas(db):
    company = _company(db)
    for index in range(12):
        _promise(db, company, days_ago=index + 1, status="open", promise=f"Promesa {index}")
    response = answer_promises_question(db, "¿qué promesas hay de ASTS?")
    assert response is not None
    assert "12 promesas de la directiva registradas" in response.answer
    assert "y 2 más en la ficha del valor" in response.answer
    assert response.answer.count("Promesa ") == 10


def test_pregunta_tecnica_con_compania_no_lo_coge(db):
    assert answer_promises_question(db, "¿cómo ves el gráfico de ASTS, bullish o bearish?") is None
    assert answer_promises_question(db, "¿qué dividendos paga ASTS?") is None


def test_concepto_con_compania_no_lo_coge(db):
    assert answer_promises_question(db, "¿Qué es la guidance de ASTS?") is None


def test_score_con_parcial_es_uno_y_medio(db):
    company = _company(db)
    _promise(db, company, days_ago=10, status="met", promise="Una cumplida")
    _promise(db, company, days_ago=9, status="partial", promise="Una parcial")
    response = answer_promises_question(db, "¿qué promesas hay de ASTS?")
    assert response is not None
    assert "Track record sobre las 2 ya resueltas: 75%" in response.answer


def test_estado_desconocido_se_muestra_literal(db):
    company = _company(db)
    _promise(db, company, days_ago=10, status="en_revision", promise="Estado raro")
    response = answer_promises_question(db, "¿qué promesas hay de ASTS?")
    assert response is not None
    assert "— en_revision." in response.answer


# --- Correcciones del auditor A3 (NO-FAV #7255) ---------------------------


def _ko(db) -> Company:
    company = Company(
        ticker="KO",
        name="Coca-Cola",
        exchange="NYSE",
        currency="USD",
        company_type="operating",
        valuation_model="unassigned",
    )
    db.add(company)
    db.commit()
    return company


def test_solo_salen_las_promesas_de_la_compania_preguntada(db):
    asts = _company(db)
    ko = _ko(db)
    _promise(db, asts, days_ago=10, status="met", promise="Promesa de ASTS")
    _promise(db, ko, days_ago=10, status="met", promise="Promesa de KO")
    response = answer_promises_question(db, "¿Qué promesas ha hecho el CEO de ASTS?")
    assert response is not None
    assert "1 promesas de la directiva registradas" in response.answer
    assert "Promesa de ASTS" in response.answer
    assert "Promesa de KO" not in response.answer


def test_falsos_positivos_de_enrutado_no_los_coge(db):
    for frase in (
        "compromisos de deuda de ASTS",
        "compromisos de capex de ASTS",
        "guidance de ASTS para 2026",
        "promesas electorales de ASTS",
        "climate pledge de ASTS",
    ):
        assert answer_promises_question(db, frase) is None, frase


def test_compromisos_y_guidance_con_contexto_de_directiva_enrutan(db):
    assert answer_promises_question(db, "compromisos de la directiva de ASTS") is not None
    assert answer_promises_question(db, "¿qué guidance dio el CEO de ASTS?") is not None


def test_cumplio_con_cuatro_palabras_en_medio_enruta(db):
    assert answer_promises_question(db, "¿cumplió la directiva de ASTS lo que dijo?") is not None


def test_que_es_lo_que_prometio_no_es_concepto(db):
    response = answer_promises_question(db, "¿qué es lo que prometió el CEO de ASTS?")
    assert response is not None


def test_aislamiento_por_tenant(db):
    db.info["tenant_id"] = 1
    asts = _company(db)
    _promise(db, asts, days_ago=10, status="met", promise="Promesa tenant uno", tenant=1)
    # La fila de otro tenant se escribe con SU contexto (la guardia de
    # escritura cruzada de database.py lo exige); la lectura se hace con el 1.
    db.info["tenant_id"] = 2
    db.add(
        ManagementPromise(
            tenant_id=2,
            company_id=asts.id,
            promise="Promesa tenant dos",
            promise_date=date(2026, 12, 1),
            expected_period="2025",
            status="met",
            evidence=[],
        )
    )
    db.commit()
    db.info["tenant_id"] = 1
    response = answer_promises_question(db, "¿Qué promesas ha hecho el CEO de ASTS?")
    assert response is not None
    assert "1 promesas de la directiva registradas" in response.answer
    assert "Promesa tenant uno" in response.answer
    assert "Promesa tenant dos" not in response.answer


def test_confianza_fijada(db):
    company = _company(db)
    _promise(db, company, days_ago=10, status="met", promise="Una")
    response = answer_promises_question(db, "¿qué promesas hay de ASTS?")
    assert response is not None
    assert response.confidence == 0.85
