"""Resolución ticker -> CIK: contraste de razón social SOLO en fichas no-US.

El mapa ticker->CIK de la SEC es de símbolos de EE. UU.: para una ficha US el
match es correcto y no se contrasta (la v1 contrastaba siempre y el auditor
midió falsos rechazos: AAPL, MSFT, META/Facebook, GOOGL/Google, P&G, GE,
BAC.PB y BBVA resolvían None, incluida la ingesta de escritura). La
contaminación medida (PRM de PRIM, S.A. en BME -> Perimeter Solutions) solo
existe cuando la ficha es NO-US y su nombre aporta identidad distinta del
ticker. name==ticker no prueba nada (50 de las 208 fichas UNKNOWN de prod):
match exacto como siempre; rechazar legítimos es peor que no limpiar.
Tests sintéticos salvo los 9 casos de regresión del auditor, que usan los
tickers medidos en prod para que no vuelvan.
"""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, Position
from app.services import catalyst_calendar_service as catalyst
from app.services import insider_service
from app.services.connectors import sec
from app.services.sec_ticker import CikIndex

TABLE = [
    ("AAPL", "0000320193", "Apple Inc."),
    ("MSFT", "0000789019", "MICROSOFT CORP"),
    ("META", "0001326801", "Meta Platforms, Inc."),
    ("GOOGL", "0001652044", "Alphabet Inc."),
    ("PG", "0000080424", "Procter & Gamble Co"),
    ("GE", "0001730168", "GE Aerospace"),
    ("BAC-PB", "0000070858", "Bank of America Corp"),
    ("PRM", "0001880319", "Perimeter Solutions, Inc."),
    ("BBVA", "0000842180", "Banco Bilbao Vizcaya Argentaria, S.A."),
    ("SAN", "0000891478", "Banco Santander, S.A."),
    ("ALF", "0001111111", "ALFA RECURSOS NATURALES LTD"),
    ("NVO", "0000353278", "NOVO NORDISK A S"),
    ("IAG", "0001222222", "International Consolidated Airlines Group, S.A."),
]
US = "NASDAQ NMS"


def _client() -> sec.SECClient:
    client = sec.SECClient()

    async def _index() -> CikIndex:
        return CikIndex(TABLE)

    client._ticker_index = _index  # type: ignore[method-assign]
    return client


def _resolve(ticker, name=None, exchange=None):
    return asyncio.run(_client().cik_for_ticker(ticker, entity_name=name, exchange=exchange))


# -- Las 9 sondas del auditor: IGUAL que en main -------------------------------


@pytest.mark.parametrize(("ticker", "name", "exchange", "cik"), [
    ("AAPL", "AAPL", US, "0000320193"),
    ("MSFT", "MSFT", US, "0000789019"),
    ("META", "Facebook", US, "0001326801"),       # renombre del mismo CIK
    ("GOOGL", "Google", US, "0001652044"),        # nombre antiguo
    ("PG", "P&G", "NYSE", "0000080424"),
    ("GE", "General Electric", "NYSE", "0001730168"),  # SEC dice GE Aerospace
    ("BAC.PB", "BAC", "NYSE", "0000070858"),      # preferente, match normalizado
    ("BBVA", "BBVA", "BME", "0000842180"),        # name==ticker: sin contraste
    ("PRM", "PRIM, S.A.", "BME", None),           # el homónimo medido: None
])
def test_sondas_del_auditor(ticker, name, exchange, cik):
    assert _resolve(ticker, name, exchange) == cik


def test_extranjero_con_nombre_compatible_resuelve():
    assert _resolve("NVO", "Novo Nordisk A/S", "OMX NORDIC COPENHAGEN") == "0000353278"
    assert _resolve("BBVA", "Banco Bilbao", "BME") == "0000842180"


def test_foreign_base_sigue_funcionando():
    assert _resolve("SAN.MC", "Banco Santander", "BME") == "0000891478"
    assert _resolve("ALF.TO", "Alfa Recursos Naturales", "TSX") == "0001111111"


def test_sin_exchange_o_sin_nombre_comportamiento_de_main():
    # Compat: sin evidencia de bolsa o de nombre no se presume nada.
    assert _resolve("PRM", "PRIM, S.A.") == "0001880319"
    assert _resolve("PRM") == "0001880319"
    assert _resolve("PRM", "PRM", "BME") == "0001880319"  # name==ticker: sin identidad


def test_extranjero_sin_razon_social_en_indice_fail_closed():
    index = CikIndex([("ZZZ", "0009999999", "")])
    assert index.lookup_named("ZZZ", "Zeta Holdings") is None


# -- lookup_named (unidad) ------------------------------------------------------


def test_lookup_named_match_acortado_y_sigla():
    index = CikIndex(TABLE)
    assert index.lookup_named("BBVA", "Banco Bilbao") == "0000842180"
    assert index.lookup_named("IAG", "International Airlines Group") == "0001222222"
    assert index.lookup_named("BBVA", "BBVA") == "0000842180"  # sigla exacta


def test_lookup_named_homonimo_y_fail_closed():
    index = CikIndex(TABLE)
    assert index.lookup_named("PRM", "PRIM, S.A.") is None
    assert index.lookup_named("PRM", None) is None
    assert index.lookup_named("NOPE", "Zeta Industries") is None


# -- Sigla estricta (auditor: un falso aceptado es peor que un falso rechazo) ---


def test_sigla_no_es_un_token_de_la_razon_social_sec():
    """AI/«AI» con CIK de C3.ai: «ai» es un token de «C3.ai», no su sigla.
    El caso canónico que originó la guarda: jamás atajo por sigla aquí."""
    from app.services.company_identity_verification import sec_name_related_to_card

    assert sec_name_related_to_card("C3.ai, Inc.", "AI") is False
    assert sec_name_related_to_card("Illinois Tool Works Inc.", "IT") is False


def test_sigla_exige_cubrir_todas_las_iniciales_de_contenido():
    from app.services.company_identity_verification import _acronym_of

    assert _acronym_of("BBVA", "Banco Bilbao Vizcaya Argentaria, S.A.") is True
    # Sobran iniciales (subsecuencia permisiva de la v1): ya no es sigla.
    assert _acronym_of("IT", "Illinois Tool Works") is False
    assert _acronym_of("AI", "C3.ai") is False
    # Mínimo 3 letras.
    assert _acronym_of("AB", "Alpha Beta") is False


def test_sigla_no_aplica_a_ficha_sin_identidad_por_la_capa_resolver():
    """name==ticker («AI»/«AI») no contrasta: la capa resolver ni siquiera
    llama al helper (card_name_carries_identity lo excluye)."""
    from app.services.company_identity_verification import name_carries_identity

    assert name_carries_identity("AI", "AI") is False


# -- Propagación: materiales, eventos, plazos, insider --------------------------


@pytest.fixture()
def engine():
    eng = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(eng)
    return eng


@pytest.fixture()
def db(engine):
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, *, ticker="PRM", name="PRIM, S.A.", exchange="BME", cik=None):
    company = Company(
        ticker=ticker, name=name, exchange=exchange, currency="EUR", sector="S",
        industry="I", company_type="general", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[], cik=cik,
    )
    db.add(company)
    db.commit()
    return company
    return company


def test_materiales_pasan_nombre_y_bolsa():
    from app.services import earnings_materials_service as svc

    vistos: list[tuple] = []

    class _SEC:
        async def cik_for_ticker(self, ticker, entity_name=None, exchange=None):
            vistos.append((ticker, entity_name, exchange))
            return None

    out = asyncio.run(
        svc.materials_for_events(
            [{"ticker": "PRM", "company": "PRIM, S.A.", "exchange": "BME",
              "date": date(2026, 12, 1).isoformat(), "fiscal_label": "Sep/2025",
              "confirmed": True}],
            date(2026, 12, 2), sec=_SEC(),
        )
    )
    assert vistos == [("PRM", "PRIM, S.A.", "BME")]
    assert out["PRM|2026-12-01"]["status"] == "sin_cobertura_sec"


def test_eventos_pasan_nombre_y_bolsa(db):
    from app.services.company_events_service import CompanyEventsService

    company = _company(db, cik=None)
    vistos: list[tuple] = []

    async def _fetch(ticker, entity_name=None, exchange=None):
        vistos.append((ticker, entity_name, exchange))
        return None

    service = CompanyEventsService(db, cik_fetcher=_fetch)
    out = asyncio.run(service.get_filings(company))
    assert vistos == [("PRM", "PRIM, S.A.", "BME")]
    assert out["sec_status"] == "unavailable"


def test_listings_por_ticker_con_desempate_por_id(db):
    """ticker duplicado: gana el id menor (la consulta ordena por id y el
    primero se queda). La UNIQUE de companies.ticker lo hace imposible hoy en
    sqlite, así que el desempate se prueba con filas simuladas; el código es
    defensivo ante históricos."""
    from types import SimpleNamespace

    rows = [
        SimpleNamespace(ticker="DUP", name="Primera, S.A.", exchange="BME"),
        SimpleNamespace(ticker="DUP", name="Segunda, S.A.", exchange="NASDAQ"),
    ]

    statements = []

    class _Result:
        def all(self):
            return rows

    class _FakeDb:
        def scalars(self, stmt):
            statements.append(stmt)
            return _Result()

    listings = catalyst.company_listings_by_ticker(_FakeDb(), {"DUP"})
    assert listings == {"DUP": ("Primera, S.A.", "BME")}
    # El desempate gana el id menor: la consulta ordena por id (sin el
    # ORDER BY el ganador sería azar).
    assert "ORDER BY" in str(statements[0]).upper()
    assert catalyst.company_listings_by_ticker(db, set()) == {}


def test_listings_por_ticker_desde_la_bd(db):
    _company(db, ticker="PRM", name="PRIM, S.A.", exchange="BME")
    assert catalyst.company_listings_by_ticker(db, {"prm"}) == {"PRM": ("PRIM, S.A.", "BME")}


def test_plazos_fetcher_por_defecto_usa_listings(db, monkeypatch):
    _company(db)
    listings = catalyst.company_listings_by_ticker(db, {"PRM"})
    vistos: list[tuple] = []

    async def _cik(ticker, entity_name=None, exchange=None):
        vistos.append((ticker, entity_name, exchange))
        return None

    async def _subs(cik):
        return None

    monkeypatch.setattr(catalyst, "_default_sec_fetchers", lambda: (_cik, _subs))
    out = asyncio.run(
        catalyst.fetch_filing_deadlines({"PRM"}, date(2026, 12, 1), date(2026, 12, 31), listings=listings)
    )
    assert vistos == [("PRM", "PRIM, S.A.", "BME")]
    assert out["status"] == "unavailable"


def test_plazos_sin_listings_no_rompen_el_fetcher_por_defecto(monkeypatch):
    vistos: list[tuple] = []

    async def _cik(ticker):
        vistos.append((ticker,))
        return "0002222222"

    async def _subs(cik):
        return None

    monkeypatch.setattr(catalyst, "_default_sec_fetchers", lambda: (_cik, _subs))
    asyncio.run(catalyst.fetch_filing_deadlines({"ZET"}, date(2026, 12, 1), date(2026, 12, 31)))
    assert vistos == [("ZET",)]


# -- insider: la política completa en el servicio -------------------------------


def _patch_insider_map(monkeypatch):
    monkeypatch.setattr(
        insider_service, "_load_cik_map",
        lambda client=None: {t: c for t, c, _ in TABLE},
    )
    monkeypatch.setattr(
        insider_service, "_CIK_TITLE_CACHE", {c: n for _, c, n in TABLE},
    )


def test_insider_politica(monkeypatch):
    _patch_insider_map(monkeypatch)
    # Homónimo no-US con identidad en el nombre: None.
    blocked = insider_service.get_signals_for_ticker(
        "PRM", entity_name="PRIM, S.A.", exchange="BME"
    )
    assert blocked["status"] == "unavailable"
    # Ficha US con nombre corto o antiguo: como main.
    ok = insider_service.get_signals_for_ticker(
        "META", entity_name="Facebook", exchange="NASDAQ", fetcher=lambda f: []
    )
    assert ok["status"] != "unavailable"
    # name==ticker: sin identidad, resuelve como antes aunque sea no-US.
    ok2 = insider_service.get_signals_for_ticker(
        "PRM", entity_name="PRM", exchange="BME", fetcher=lambda f: []
    )
    assert ok2["status"] != "unavailable"
    # Sin nombre: comportamiento anterior.
    ok3 = insider_service.get_signals_for_ticker("PRM", fetcher=lambda f: [])
    assert ok3["status"] != "unavailable"


def test_insider_sin_titulo_sec_fail_closed(monkeypatch):
    monkeypatch.setattr(insider_service, "_load_cik_map", lambda client=None: {"PRM": "0001880319"})
    monkeypatch.setattr(insider_service, "_CIK_TITLE_CACHE", {})
    out = insider_service.get_signals_for_ticker("PRM", entity_name="PRIM, S.A.", exchange="BME")
    assert out["status"] == "unavailable"


# -- Ruta de escritura: la bolsa llega al resolver (mutante M10 sobrevivia) -----


def test_ingesta_pasa_bolsa_de_la_ficha_al_resolver(db, monkeypatch):
    """La ingesta SEC (escritura) pasa la bolsa de la ficha a cik_for_ticker:
    sin ella la puerta «solo no-US» no existe y PRM de PRIM, S.A. escribiría
    los hechos de Perimeter."""
    from app.services import financial_ingestion_service as ingestion

    captura = {}

    class _Fake:
        async def cik_for_ticker(self, ticker, entity_name=None, exchange=None):
            captura.update(ticker=ticker, entity_name=entity_name, exchange=exchange)
            return None

    monkeypatch.setattr(ingestion, "SECClient", _Fake)
    company = _company(db, ticker="PRM", name="PRIM, S.A.", exchange="BME")
    with pytest.raises(RuntimeError, match="Sin CIK"):
        asyncio.run(
            ingestion.FinancialIngestionService().refresh_from_sec(db=db, company=company)
        )
    assert captura == {"ticker": "PRM", "entity_name": "PRIM, S.A.", "exchange": "BME"}


def test_tracked_refresh_resuelve_el_listado_sec_sin_contraste(db, monkeypatch):
    """La retirada de homónimos del refresco rastreado pide el CIK del ticker
    SEC SIN contraste de identidad: el contraste es la propia auditoría
    (sec_identity_mismatch sobre el entityName de company_facts). Pedirlo en
    la resolución era circular y dejaba la vía orgánica muerta (LRE, #6415)."""
    from app.services import tracked_financial_refresh as tracked

    captura = {}

    class _Fake:
        async def cik_of_sec_listing(self, ticker):
            captura["ticker"] = ticker
            return None

    monkeypatch.setattr(tracked, "SECClient", _Fake)
    company = _company(db, ticker="PRM", name="PRIM, S.A.", exchange="BME")
    assert asyncio.run(tracked.retire_sec_homonym_facts(db, company)) is False
    assert captura == {"ticker": "PRM"}


# -- Cableado ruta -> servicio (los mutantes M-K y M-L sobrevivian) -------------


def _route_app(engine):
    import main
    from app.core.database import get_db

    def override():
        with Session(engine) as session:
            session.info["tenant_id"] = "tenant-test"
            yield session

    main.app.dependency_overrides[get_db] = override
    return TestClient(main.app, raise_server_exceptions=False), main


def test_ruta_catalizadores_pasa_listings_a_plazos(db, engine, monkeypatch):
    """La ruta calcula (nombre, bolsa) por ticker y los pasa a fetch_filing_deadlines:
    sin ese cableado el contraste SEC de los plazos nunca ve la ficha."""
    from app.services.connectors import earnings_calendar as connector

    connector._day_cache.clear()  # cache de día a nivel módulo: el test la deja fría

    company = Company(
        ticker="AAA", name="Acme Alpha Inc.", exchange="NASDAQ", currency="USD",
        sector="S", industry="I", company_type="holding", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    db.add(Position(company_id=company.id, quantity=Decimal("5"), average_cost=1,
                    market_price=1, currency="USD"))
    db.commit()

    async def fake_json(url, params, client):
        return {"data": {"rows": [], "calendar": {"rows": []}}}

    monkeypatch.setattr(connector, "_get_json", fake_json)

    seen = {}

    async def spy_deadlines(tickers, start, end, **kwargs):
        seen["tickers"] = set(tickers)
        seen["listings"] = kwargs.get("listings")
        return {"status": "ok", "events": [], "errors": []}

    monkeypatch.setattr(catalyst, "fetch_filing_deadlines", spy_deadlines)

    client, main = _route_app(engine)
    try:
        res = client.get("/api/calendar/catalysts?desde=2026-10-14&hasta=2026-10-28")
    finally:
        main.app.dependency_overrides.clear()
        connector._day_cache.clear()
    assert res.status_code == 200
    assert seen["tickers"] == {"AAA"}
    assert seen["listings"] == {"AAA": ("Acme Alpha Inc.", "NASDAQ")}


def test_ruta_insider_pasa_identidad_de_la_ficha(db, engine, monkeypatch):
    _company(db, ticker="PRM", name="PRIM, S.A.", exchange="BME")
    calls = {}

    def spy(ticker, *, cik, entity_name, exchange, limit, db, tenant_id, live_scan):
        calls.update(cik=cik, entity_name=entity_name, exchange=exchange)
        return {"ticker": ticker, "signals": []}

    monkeypatch.setattr(insider_service, "get_signals_for_ticker", spy)
    client, main = _route_app(engine)
    try:
        res = client.get("/api/insider/signals?ticker=PRM")
    finally:
        main.app.dependency_overrides.clear()
    assert res.status_code == 200
    assert calls == {"cik": None, "entity_name": "PRIM, S.A.", "exchange": "BME"}


def test_ruta_insider_fail_open_si_la_ficha_no_se_puede_leer(db, engine, monkeypatch):
    """Si la consulta de la ficha falla, el endpoint sigue como antes (sin
    contraste), nunca 500: el contraste es un extra."""
    calls = {}

    def spy(ticker, *, cik, entity_name, exchange, limit, db, tenant_id, live_scan):
        calls.update(entity_name=entity_name, exchange=exchange)
        return {"ticker": ticker, "signals": []}

    def roto(*_args, **_kwargs):
        raise RuntimeError("bd caida")

    monkeypatch.setattr(insider_service, "get_signals_for_ticker", spy)
    monkeypatch.setattr(db, "scalars", roto)

    import main
    from app.core.database import get_db

    def override():
        yield db

    main.app.dependency_overrides[get_db] = override
    client = TestClient(main.app, raise_server_exceptions=False)
    try:
        res = client.get("/api/insider/signals?ticker=PRM")
    finally:
        main.app.dependency_overrides.clear()
    assert res.status_code == 200
    assert calls == {"entity_name": None, "exchange": None}
