"""Alta en watchlist crea la ficha Company minima (sin red) para que el calendario y el refresco la vean.

Prod, 7-dic-2026: 9 simbolos de la watchlist del tenant 2 no tenian fila Company (el stub nacia solo en el
worker de tesis) y quedaban fuera del calendario. El alta usa ensure_company_stub sin enriquecer: idempotente,
sin red, sin inventar divisa, sin pisar una ficha existente.
"""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, WatchItem
from app.seed import seed
from app.services import company_enrichment_service as ces
from tests.auth_helpers import auth_settings, signed_request
from tests.test_watchlist_add_validation import jobs, probes  # noqa: F401

SECRET = "watchlist-stub-secret"


@pytest.fixture()
def caller(monkeypatch):
    init_db()
    seed()
    monkeypatch.setattr(
        auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET, app_env="test")
    )
    client = TestClient(main.app, raise_server_exceptions=False)

    def make(tenant: str):
        return lambda method, path, body=None: signed_request(
            client, SECRET, f"st-{tenant}", f"user-st-{tenant}", method, path, json_body=body
        )

    return make


@pytest.fixture()
def enrich_calls(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(ces.CompanyEnrichmentService, "enrich",
                        lambda self, db, company, **kw: calls.append(company.ticker) or False)
    return calls


def _companies(ticker: str) -> list[Company]:
    db = SessionLocal()
    try:
        return list(db.scalars(select(Company).where(Company.ticker == ticker)).all())
    finally:
        db.close()


def test_alta_crea_ficha_minima_sin_red_ni_divisa_inventada(caller, jobs, probes, enrich_calls):  # noqa: F811
    symbol = f"ZS{uuid4().hex[:4].upper()}.MC"
    from app.services.watchlist_ticker_validation import ProbeResult

    probes[0][symbol] = ProbeResult(exists=True)
    response = caller(uuid4().hex[:6])("POST", "/api/watchlist", {"symbol": symbol})
    assert response.status_code == 201, response.text
    rows = _companies(symbol)
    assert len(rows) == 1
    assert rows[0].name == symbol and rows[0].exchange == "UNKNOWN"
    assert (rows[0].currency or "") == ""  # sin divisa inventada (no se llama a fill_default_currency); un simbolo con sufijo (.MC) conserva su simbolo Yahoo, uno pelado daria yahoo_symbol None
    assert enrich_calls == []  # sin red en la ruta del alta


def test_alta_no_pisa_una_ficha_existente(caller, jobs, probes, enrich_calls):  # noqa: F811
    response = caller(uuid4().hex[:6])("POST", "/api/watchlist", {"symbol": "msft"})
    assert response.status_code == 201, response.text
    rows = _companies("MSFT")
    assert len(rows) == 1 and rows[0].exchange != "UNKNOWN" and rows[0].name != "MSFT"
    assert enrich_calls == []


def test_dos_tenants_comparten_una_sola_ficha_y_tienen_su_watch_item(caller, jobs, probes):  # noqa: F811
    from app.services.watchlist_ticker_validation import ProbeResult

    symbol = f"ZT{uuid4().hex[:4].upper()}.MC"
    probes[0][symbol] = ProbeResult(exists=True)
    a, b = uuid4().hex[:6], uuid4().hex[:6]
    assert caller(a)("POST", "/api/watchlist", {"symbol": symbol}).status_code == 201
    assert caller(b)("POST", "/api/watchlist", {"symbol": symbol}).status_code == 201
    assert len(_companies(symbol)) == 1
    db = SessionLocal()
    try:
        assert db.scalar(select(func.count()).select_from(WatchItem).where(WatchItem.symbol == symbol)) == 2
    finally:
        db.close()
    # repetir el alta del mismo tenant: idempotente, sin segunda ficha
    assert caller(a)("POST", "/api/watchlist", {"symbol": symbol}).status_code == 201
    assert len(_companies(symbol)) == 1


def test_si_la_ficha_falla_el_alta_sigue_funcionando(caller, jobs, probes, monkeypatch):  # noqa: F811
    from app.services.watchlist_ticker_validation import ProbeResult

    def boom(*a, **k):
        raise RuntimeError("fallo simulado")

    monkeypatch.setattr(ces, "ensure_company_stub", boom)
    symbol = f"ZF{uuid4().hex[:4].upper()}.MC"
    probes[0][symbol] = ProbeResult(exists=True)
    call = caller(uuid4().hex[:6])
    assert call("POST", "/api/watchlist", {"symbol": symbol}).status_code == 201
    assert symbol in [i["symbol"] for i in call("GET", "/api/watchlist").json()]
    assert ("thesis", symbol) in jobs  # los trabajos siguen encolandose


def test_el_worker_si_enriquece_una_ficha_minima_nacida_en_el_alta(enrich_calls):
    """Una ficha sin bolsa ni divisa (la del alta) NO queda sin enriquecer para siempre: el worker de tesis la enriquece."""
    init_db()
    db = SessionLocal()
    try:
        sym, full = f"ZW{uuid4().hex[:4].upper()}", f"ZX{uuid4().hex[:4].upper()}"
        ces.ensure_company_stub(db, sym, enrich=False)
        assert enrich_calls == []
        db.add(Company(ticker=full, name="Completa", exchange="NYSE", currency="USD",
                       company_type="research_candidate", valuation_model="unassigned"))
        db.commit()
        ces.ensure_company_stub(db, sym)
        ces.ensure_company_stub(db, full)
        assert enrich_calls == [sym]  # la completa no se re-enriquece
        db.rollback()
    finally:
        db.close()


def test_el_worker_solo_enriquece_la_ficha_sin_bolsa_Y_sin_divisa(enrich_calls):
    """Bolsa UNKNOWN con divisa (import masivo USD) o divisa vacia con bolsa real NO se re-enriquecen: solo la minima del alta."""
    init_db()
    db = SessionLocal()
    try:
        u = uuid4().hex[:4].upper()
        unk_usd, nyse_empty = f"ZU{u}", f"ZN{u}"
        for t, ex, cur in ((unk_usd, "UNKNOWN", "USD"), (nyse_empty, "NYSE", "")):
            db.add(Company(ticker=t, name=t, exchange=ex, currency=cur,
                           company_type="research_candidate", valuation_model="unassigned"))
        db.commit()
        ces.ensure_company_stub(db, unk_usd)
        ces.ensure_company_stub(db, nyse_empty)
        assert enrich_calls == []
        db.rollback()
    finally:
        db.close()


def test_un_alias_crea_la_ficha_del_ticker_canonico_no_la_de_lo_escrito(caller, jobs, probes, enrich_calls):  # noqa: F811
    response = caller(uuid4().hex[:6])("POST", "/api/watchlist", {"symbol": "facebook"})
    assert response.status_code == 201 and response.json()["symbol"] == "META"
    assert _companies("FACEBOOK") == [] and len(_companies("META")) == 1
