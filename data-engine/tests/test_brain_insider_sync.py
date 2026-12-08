"""Insiders bajo demanda: Form 4 directo de la SEC antes de responder.

La pregunta es la real del probing en prod: «¿qué operaciones insider ha
habido en ASTS?» respondía «no tengo operaciones insider guardadas» porque
el valor nunca se había ingerido. Con el cableado, el chat sincroniza los
Form 4 desde SEC EDGAR (gratuito) ANTES de responder, como ya hacía con los
dividendos; sin red, responde con lo guardado (o el hueco declarado).
"""

import asyncio
from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Company, InsiderFiling, InsiderTransaction
from app.models.entities import Base
from app.services.brain_data_tools import insider_ticker_without_records
from app.services.chat_service import ChatService

NICO_QUESTION = "¿Qué operaciones insider ha habido en ASTS?"


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    # La sincronización Form 4 corre en un hilo (asyncio.to_thread) como en
    # prod: sqlite en memoria es por conexión, así que se comparte el pool.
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
        session.commit()
        yield session


def _filing(db, accession="0001-26-000001", tenant=1):
    filing = InsiderFiling(
        tenant_id=tenant,
        accession_number=accession,
        form="4",
        issuer_cik="0001234567",
        issuer_ticker="ASTS",
        issuer_name="AST SpaceMobile",
        filing_date="2026-11-20",
        parser_version="test",
        status="parsed",
    )
    db.add(filing)
    db.flush()
    return filing


def _tx(db, filing, *, fingerprint="fp-1"):
    row = InsiderTransaction(
        tenant_id=1,
        fingerprint=fingerprint,
        filing_id=filing.id,
        accession_number=filing.accession_number,
        form="4",
        issuer_ticker="ASTS",
        insider="Abel Avellan",
        role="officer",
        officer_title="CEO",
        code="P",
        acquired_disposed="A",
        shares=1000,
        price=50.0,
        value=50000.0,
        tx_date="2026-11-19",
        is_derivative=False,
        rule_10b5_1=False,
    )
    db.add(row)
    db.commit()
    return row


# --- helper ---------------------------------------------------------------


def test_helper_devuelve_ticker_sin_registros(db):
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"


def test_helper_none_con_registros(db):
    _tx(db, _filing(db))
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


def test_helper_none_sin_pregunta_insider(db):
    assert insider_ticker_without_records(db, "¿cómo está el mercado?") is None


def test_helper_none_con_verbo_de_operar(db):
    assert insider_ticker_without_records(db, "¿debo comprar por los insiders de ASTS?") is None


def test_helper_none_con_mi_cartera(db):
    assert insider_ticker_without_records(db, "¿qué insiders hay en mi cartera?") is None
    assert insider_ticker_without_records(db, "¿insiders de mis posiciones?") is None


def test_helper_none_con_otra_intencion(db):
    assert insider_ticker_without_records(db, "¿dividendos e insiders de ASTS?") is None
    assert insider_ticker_without_records(db, "compara insiders de ASTS") is None
    assert insider_ticker_without_records(db, "¿precio e insiders de ASTS?") is None


def test_helper_none_sin_compania(db):
    assert insider_ticker_without_records(db, "¿qué insiders han vendido este mes?") is None


def test_helper_none_sin_tenant(db):
    db.info.pop("tenant_id", None)
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


def test_helper_none_con_tenant_no_entero(db):
    db.info["tenant_id"] = "tenant-test"
    assert insider_ticker_without_records(db, NICO_QUESTION) is None


# --- wiring ---------------------------------------------------------------


def _fake_sync_inserta_una_compra(ticker, **kwargs):
    db = kwargs["db"]
    company = db.scalars(select(Company).where(Company.ticker == ticker)).one()
    filing = InsiderFiling(
        tenant_id=kwargs["tenant_id"],
        accession_number="0001-26-999999",
        form="4",
        issuer_cik="0001234567",
        issuer_ticker=company.ticker,
        issuer_name=company.name,
        filing_date=str(date(2026, 11, 20)),
        parser_version="test",
        status="parsed",
    )
    db.add(filing)
    db.flush()
    db.add(
        InsiderTransaction(
            tenant_id=kwargs["tenant_id"],
            fingerprint="fp-sync-1",
            filing_id=filing.id,
            accession_number=filing.accession_number,
            form="4",
            issuer_ticker=company.ticker,
            insider="Abel Avellan",
            role="officer",
            officer_title="CEO",
            code="P",
            acquired_disposed="A",
            shares=1000,
            price=50.0,
            value=50000.0,
            tx_date="2026-11-19",
            is_derivative=False,
            rule_10b5_1=False,
        )
    )
    db.commit()
    return {"ticker": ticker, "status": "ok", "signals": []}


def test_chat_sincroniza_form4_antes_de_responder(db, monkeypatch):
    llamadas = []

    def _fake(ticker, **kwargs):
        llamadas.append((ticker, kwargs))
        return _fake_sync_inserta_una_compra(ticker, **kwargs)

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _fake)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert len(llamadas) == 1
    ticker, kwargs = llamadas[0]
    assert ticker == "ASTS"
    assert kwargs["tenant_id"] == 1
    assert kwargs["entity_name"] == "AST SpaceMobile"
    assert kwargs["exchange"] == "NASDAQ"
    assert "Abel Avellan" in response.answer
    assert "compró" in response.answer
    assert "SEC Form 4" in response.answer


def test_chat_no_sincroniza_cuando_ya_hay_registros(db, monkeypatch):
    _tx(db, _filing(db))
    llamadas = []
    monkeypatch.setattr(
        "app.services.insider_service.get_signals_for_ticker",
        lambda *a, **k: llamadas.append(1),
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert llamadas == []
    assert "Abel Avellan" in response.answer


def test_chat_declara_el_hueco_si_la_sync_falla(db, monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("sec.gov caido")

    monkeypatch.setattr("app.services.insider_service.get_signals_for_ticker", _boom)
    rollbacks = []
    real_rollback = db.rollback

    def _rollback():
        rollbacks.append(1)
        real_rollback()

    monkeypatch.setattr(db, "rollback", _rollback)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, NICO_QUESTION, "portfolio", None, use_jev=False)
    )
    assert response is not None
    assert "No tengo operaciones insider guardadas de ASTS" in response.answer
    assert rollbacks == [1]  # la sesión queda limpia tras el fallo


def test_helper_none_pregunta_de_otro_tipo_con_compania(db):
    assert insider_ticker_without_records(db, "¿cómo ves el gráfico de ASTS, bullish o bearish?") is None
    assert insider_ticker_without_records(db, "¿qué noticias hay de ASTS?") is None


def test_helper_none_insider_de_mi_cartera_con_ticker(db):
    assert insider_ticker_without_records(db, "¿insiders de ASTS de mi cartera?") is None


def test_helper_registros_de_otro_tenant_no_cuentan(db):
    # La fila insider del tenant 2 se escribe con SU contexto; con la sesión
    # del tenant 1 el helper sigue viendo cero registros y pide sincronizar.
    db.info["tenant_id"] = 2
    filing = _filing(db, tenant=2)
    db.add(
        InsiderTransaction(
            tenant_id=2,
            fingerprint="fp-t2",
            filing_id=filing.id,
            accession_number=filing.accession_number,
            form="4",
            issuer_ticker="ASTS",
            insider="Otro Tenant",
            code="P",
            tx_date="2026-11-19",
            is_derivative=False,
            rule_10b5_1=False,
        )
    )
    db.commit()
    db.info["tenant_id"] = 1
    assert insider_ticker_without_records(db, NICO_QUESTION) == "ASTS"
