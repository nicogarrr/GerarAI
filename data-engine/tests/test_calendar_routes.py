"""Rutas /api/calendar: helpers de rango, conectores degradados y feed ICS.

Sobre main (44.8%) estaban sin ejercitar los endpoints /earnings,
/dividends, /followed, /portfolio-upcoming, /followed/materials,
/catalysts, /ipos y las rutas del feed ICS. Los conectores y servicios se
sustituyen por dobles: aqui se fija el comportamiento de la ruta (rangos,
400 de validacion, nunca 5xx por el proveedor), no el de los servicios.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.api.routes.calendar as calendar_route
import app.services.catalyst_calendar_service as catalyst_service
import app.services.earnings_dates_service as earnings_dates_service
import app.services.connectors.earnings_calendar as earnings_connector
import app.services.connectors.ipo_calendar as ipo_connector
from app.api.routes.calendar import (
    FeedCreate,
    _empty_connector,
    _feed_state,
    _madrid_today,
    _plus_days,
    _resolve_range,
    calendar_feed_create,
    calendar_feed_public,
    calendar_feed_revoke,
    calendar_feed_status,
    catalysts_calendar,
    dividends_calendar,
    earnings_calendar,
    followed_earnings_calendar,
    followed_materials,
    ipo_calendar,
    portfolio_upcoming_dates,
)
from app.models.entities import Base, Company, EarningsDate


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as db:
        yield db
    engine.dispose()


# --- helpers de fechas -------------------------------------------------


def test_madrid_today_usa_la_zona_de_madrid():
    # 23:30 UTC del 10 de enero ya es dia 11 en Madrid (CET, UTC+1).
    now = datetime(2026, 1, 10, 23, 30, tzinfo=UTC)
    assert _madrid_today(now) == date(2026, 1, 11)


def test_empty_connector_tiene_el_contrato_de_uno_vacio():
    assert asyncio.run(_empty_connector()) == {"status": "ok", "events": [], "errors": []}


def test_plus_days_desbordamiento_es_400_no_500():
    with pytest.raises(HTTPException) as exc:
        _plus_days(date(9999, 12, 31), 1)
    assert exc.value.status_code == 400


def test_resolve_range_por_defecto_siete_dias():
    start, end = _resolve_range(date(2026, 3, 1), None)
    assert (end - start).days == 7


def test_resolve_range_invertido_es_400():
    with pytest.raises(HTTPException) as exc:
        _resolve_range(date(2026, 3, 10), date(2026, 3, 1))
    assert exc.value.status_code == 400


def test_resolve_range_por_encima_del_maximo_es_400():
    with pytest.raises(HTTPException) as exc:
        _resolve_range(date(2026, 3, 1), date(2026, 12, 31))
    assert exc.value.status_code == 400
    assert "31" in exc.value.detail


# --- /earnings y /dividends ---------------------------------------------


def test_earnings_delega_en_el_conector(monkeypatch):
    llamadas = {}

    async def fake(start, end):
        llamadas["rango"] = (start, end)
        return {"status": "ok", "events": [], "errors": []}

    monkeypatch.setattr(earnings_connector, "fetch_earnings_range", fake)
    out = asyncio.run(earnings_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 5)))
    assert out["status"] == "ok"
    assert llamadas["rango"] == (date(2026, 3, 1), date(2026, 3, 5))


def test_earnings_error_de_conector_es_400(monkeypatch):
    async def fake(start, end):
        raise ValueError("rango no soportado")

    monkeypatch.setattr(earnings_connector, "fetch_earnings_range", fake)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(earnings_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 5)))
    assert exc.value.status_code == 400


def test_dividends_delega_en_el_conector(monkeypatch):
    async def fake(start, end):
        return {"status": "partial", "events": [{"ticker": "AAPL"}], "errors": ["timeout"]}

    monkeypatch.setattr(earnings_connector, "fetch_dividends_range", fake)
    out = asyncio.run(dividends_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 5)))
    # El fallo del proveedor se declara en status, nunca 5xx.
    assert out["status"] == "partial"
    assert out["errors"] == ["timeout"]


# --- /followed y /portfolio-upcoming ------------------------------------


def test_followed_rango_invertido_es_400(db):
    with pytest.raises(HTTPException) as exc:
        followed_earnings_calendar(desde=date(2026, 3, 10), hasta=date(2026, 3, 1), db=db)
    assert exc.value.status_code == 400


def test_followed_rango_largo_es_400(db):
    with pytest.raises(HTTPException) as exc:
        followed_earnings_calendar(desde=date(2026, 1, 1), hasta=date(2027, 6, 1), db=db)
    assert exc.value.status_code == 400


@pytest.mark.parametrize(
    ('clock', 'madrid_day'),
    [
        (datetime(2026, 1, 10, 23, 30, tzinfo=UTC), date(2026, 1, 11)),
        (datetime(2026, 7, 10, 22, 30, tzinfo=UTC), date(2026, 7, 11)),
    ],
)
def test_followed_uses_the_madrid_day_to_choose_upcoming_over_a_past_estimate(db, monkeypatch, clock, madrid_day):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.astimezone(tz) if tz is not None else clock.replace(tzinfo=None)

    company = Company(ticker='FIXTURE', name='Fixture', exchange='NYSE', currency='USD')
    monkeypatch.setattr(earnings_dates_service, 'datetime', FixedDatetime)
    monkeypatch.setattr(calendar_route, 'datetime', FixedDatetime)
    monkeypatch.setattr(
        earnings_dates_service, 'followed_companies',
        lambda db: {'FIXTURE': {'company': company, 'origin': 'watchlist'}},
    )
    monkeypatch.setattr(earnings_dates_service, 'watch_symbols_without_company', lambda db: {})
    yesterday = madrid_day - timedelta(days=1)
    db.add_all([
        EarningsDate(ticker='FIXTURE', event_date=yesterday, source='yahoo', source_label='Yesterday fixture', confirmed=False, fetched_at=clock),
        EarningsDate(ticker='FIXTURE', event_date=madrid_day, source='yahoo', source_label='Today fixture', confirmed=True, fetched_at=clock),
    ])
    db.commit()

    response = followed_earnings_calendar(desde=yesterday, hasta=madrid_day, db=db)
    assert [day['date'] for day in response['days']] == [madrid_day.isoformat()]
    assert response['days'][0]['events'][0]['confirmed'] is True
    assert response['without_date_in_range'] == []


def test_followed_delega_en_el_servicio(db, monkeypatch):
    import app.services.earnings_dates_service as eds

    capturado = {}

    def fake_calendar(db_, start, end, *, reference_day):
        capturado["rango"] = (start, end)
        capturado["hoy"] = reference_day
        return {"days": []}

    monkeypatch.setattr(eds, "followed_calendar", fake_calendar)
    monkeypatch.setattr(calendar_route, "_madrid_today", lambda: date(2026, 4, 15))
    out = followed_earnings_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 10), db=db)
    assert out == {"days": []}
    assert capturado["rango"] == (date(2026, 3, 1), date(2026, 3, 10))
    assert capturado["hoy"] == date(2026, 4, 15)


def test_portfolio_upcoming_delega_en_el_servicio(db, monkeypatch):
    import app.services.earnings_dates_service as eds

    monkeypatch.setattr(eds, "portfolio_upcoming", lambda db_, start, end: {"items": []})
    out = portfolio_upcoming_dates(desde=date(2026, 3, 1), hasta=date(2026, 3, 10), db=db)
    assert out == {"items": []}


def test_portfolio_upcoming_rango_invertido_es_400(db):
    with pytest.raises(HTTPException) as exc:
        portfolio_upcoming_dates(desde=date(2026, 3, 10), hasta=date(2026, 3, 1), db=db)
    assert exc.value.status_code == 400


# --- /followed/materials -------------------------------------------------


def test_followed_materials_solo_eventos_confirmados(db, monkeypatch):
    import app.services.connectors.sec as sec_mod
    import app.services.earnings_dates_service as eds
    import app.services.earnings_materials_service as ems

    monkeypatch.setattr(
        eds,
        "followed_calendar",
        lambda db_, start, end: {
            "days": [
                {
                    "events": [
                        {"ticker": "AAPL", "confirmed": True},
                        {"ticker": "MSFT", "confirmed": None},
                    ]
                }
            ]
        },
    )
    vistos = {}

    async def fake_materials(events, today, *, sec):
        vistos["events"] = events
        return {"AAPL|x": {"ok": True}}

    monkeypatch.setattr(ems, "materials_for_events", fake_materials)
    monkeypatch.setattr(sec_mod, "SECClient", lambda: SimpleNamespace())
    out = asyncio.run(followed_materials(db=db))
    # Solo el evento confirmado pasa a buscar materiales.
    assert [e["ticker"] for e in vistos["events"]] == ["AAPL"]
    assert out["items"] == {"AAPL|x": {"ok": True}}
    assert out["as_of"]


# --- /catalysts ----------------------------------------------------------


def _fake_catalyst_common(monkeypatch, held, held_us, watch_us, watch_all):
    monkeypatch.setattr(catalyst_service, "held_tickers", lambda db_: (held, held_us))
    monkeypatch.setattr(catalyst_service, "watchlist_tickers_both", lambda db_, h, us: (watch_us, watch_all))
    monkeypatch.setattr(catalyst_service, "company_listings_by_ticker", lambda db_, us: {})
    monkeypatch.setattr(catalyst_service, "pending_actions", lambda db_, s, e: [])
    monkeypatch.setattr(catalyst_service, "upcoming_dividend_records", lambda db_, t, s, e: [])
    monkeypatch.setattr(
        earnings_dates_service, "followed_calendar",
        lambda db_, s, e: {"days": [], "followed_count": len(held) + len(watch_all)},
    )


def test_catalysts_sin_cartera_ni_watchlist_devuelve_ceros(db, monkeypatch):
    _fake_catalyst_common(monkeypatch, set(), set(), set(), set())
    out = asyncio.run(catalysts_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 14), db=db))
    assert out["status"] == "ok"
    assert out["count"] == 0
    assert out["events"] == []
    assert out["held_count"] == 0 and out["watchlist_count"] == 0


def test_catalysts_con_us_cruza_conectores(db, monkeypatch):
    _fake_catalyst_common(monkeypatch, {"AAPL"}, {"AAPL"}, set(), set())
    monkeypatch.setattr(
        catalyst_service,
        "build_catalysts",
        lambda **kw: [{"date": "2026-03-05", "type": "earnings", "ticker": "AAPL"}],
    )

    async def fake_earnings(start, end):
        return {"status": "ok", "events": [], "errors": []}

    async def fake_dividends(start, end):
        return {"status": "ok", "events": [], "errors": []}

    async def fake_filings(tickers, start, end, budget_seconds, listings=None):
        return {
            "status": "ok",
            "events": [{"date": "2026-03-06", "type": "filing_deadline", "ticker": "AAPL"}],
            "errors": [],
        }

    monkeypatch.setattr(earnings_connector, "fetch_earnings_range", fake_earnings)
    monkeypatch.setattr(earnings_connector, "fetch_dividends_range", fake_dividends)
    monkeypatch.setattr(catalyst_service, "fetch_filing_deadlines", fake_filings)
    out = asyncio.run(catalysts_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 14), db=db))
    assert out["count"] == 2
    # Ordenado por fecha y luego por tipo.
    assert [e["type"] for e in out["events"]] == ["earnings", "filing_deadline"]
    assert out["held_count"] == 1


@pytest.mark.parametrize(
    ("degraded", "expected_status"),
    [
        ([], "ok"),
        (["filings"], "partial"),
        (["earnings", "dividends"], "partial"),
        (["earnings", "dividends", "filings"], "unavailable"),
    ],
)
def test_catalysts_declara_solo_las_fuentes_incompletas(db, monkeypatch, degraded, expected_status):
    _fake_catalyst_common(monkeypatch, {"ACME"}, {"ACME"}, set(), set())
    monkeypatch.setattr(
        catalyst_service, "upcoming_dividend_records",
        lambda *_: [{"ticker": "ACME", "pay_date": "2026-03-05", "source": "fmp"}],
    )

    def source(name):
        async def fetch(*args, **kwargs):
            return {
                "status": "unavailable" if name in degraded else "ok",
                "events": [],
                "errors": ["detalle interno"] if name in degraded else [],
            }
        return fetch

    monkeypatch.setattr(earnings_connector, "fetch_earnings_range", source("earnings"))
    monkeypatch.setattr(earnings_connector, "fetch_dividends_range", source("dividends"))
    monkeypatch.setattr(catalyst_service, "fetch_filing_deadlines", source("filings"))
    result = asyncio.run(catalysts_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 14), db=db))
    assert result["status"] == expected_status
    assert result["incomplete_sources"] == degraded
    assert [event["type"] for event in result["events"]] == ["dividend_payment"]


def test_catalysts_sin_us_no_llama_a_los_conectores(db, monkeypatch):
    _fake_catalyst_common(monkeypatch, {"SAN.MC"}, set(), set(), set())
    monkeypatch.setattr(catalyst_service, "build_catalysts", lambda **kw: [])
    llamadas = []

    async def fake_earnings(start, end):
        llamadas.append("earnings")
        return {"status": "ok", "events": [], "errors": []}

    monkeypatch.setattr(earnings_connector, "fetch_earnings_range", fake_earnings)
    monkeypatch.setattr(earnings_connector, "fetch_dividends_range", fake_earnings)
    out = asyncio.run(catalysts_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 14), db=db))
    # Sin posiciones US no se pregunta a NASDAQ/EDGAR.
    assert llamadas == []
    assert out["status"] == "ok"
    assert out["count"] == 0


def test_catalysts_une_resultados_guardados_sin_duplicar_nasdaq(db, monkeypatch):
    # Regresion calendario vacio: solo se cruzaba NASDAQ en vivo (US, ventana
    # corta). La fecha ya guardada de una no-US de la watchlist (sin ficha)
    # no salia aunque constara en BD; la de AAPL el mismo dia que NASDAQ no
    # debe duplicarse.
    _fake_catalyst_common(monkeypatch, {"AAPL"}, {"AAPL"}, set(), set())
    monkeypatch.setattr(
        catalyst_service, "build_catalysts",
        lambda **kw: [{"date": "2026-03-05", "type": "earnings", "ticker": "AAPL",
                       "title": "Resultados trimestrales", "detail": None,
                       "source": "NASDAQ", "origin": "cartera"}],
    )
    monkeypatch.setattr(
        earnings_dates_service, "followed_calendar",
        lambda db_, s, e: {"followed_count": 2, "days": [
            {"date": "2026-03-05", "events": [
                {"ticker": "AAPL", "date": "2026-03-05", "origin": "cartera",
                 "session": None, "fiscal_label": None, "confirmed": True,
                 "source": "Yahoo Finance (calendarEvents)"}]},
            {"date": "2026-03-10", "events": [
                {"ticker": "SAN.MC", "date": "2026-03-10", "origin": "watchlist",
                 "session": None, "fiscal_label": "Dic/2025", "confirmed": False,
                 "source": "Yahoo Finance (calendarEvents)"}]},
        ]},
    )

    async def fake_source(*args, **kwargs):
        return {"status": "ok", "events": [], "errors": []}

    monkeypatch.setattr(earnings_connector, "fetch_earnings_range", fake_source)
    monkeypatch.setattr(earnings_connector, "fetch_dividends_range", fake_source)
    monkeypatch.setattr(catalyst_service, "fetch_filing_deadlines", fake_source)
    out = asyncio.run(catalysts_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 31), db=db))
    assert [e["ticker"] for e in out["events"]] == ["AAPL", "SAN.MC"]
    assert out["count"] == 2
    san = out["events"][1]
    assert san["origin"] == "watchlist" and "fecha estimada" in san["detail"]
    # La seguida sin ficha cuenta: la pagina no debe decir «no sigues a nadie».
    assert out["watchlist_count"] == 1


def test_catalysts_ventana_por_defecto_30_dias(db, monkeypatch):
    # 14 dias sin resultados ni dividendos de lo seguido era lo normal y la
    # pagina se leia vacia/roto; el tope del conector NASDAQ es 31 dias.
    _fake_catalyst_common(monkeypatch, {"SAN.MC"}, set(), set(), set())
    monkeypatch.setattr(catalyst_service, "build_catalysts", lambda **kw: [])
    monkeypatch.setattr(calendar_route, "_madrid_today", lambda: date(2026, 3, 1))
    out = asyncio.run(catalysts_calendar(db=db))
    assert out["desde"] == "2026-03-01" and out["hasta"] == "2026-03-31"


# --- /ipos ----------------------------------------------------------------


def test_ipos_cubre_mes_actual_y_siguiente(monkeypatch):
    meses = {}

    async def fake(months):
        meses["n"] = len(months)
        return {"status": "ok", "ipos": []}

    monkeypatch.setattr(ipo_connector, "fetch_ipo_calendar", fake)
    out = asyncio.run(ipo_calendar())
    assert out["status"] == "ok"
    assert meses["n"] == ipo_connector.DEFAULT_MONTHS


# --- feed ICS --------------------------------------------------------------


def test_feed_state_sin_suscripcion():
    assert _feed_state(None) == {
        "active": False,
        "scope": None,
        "created_at": None,
        "last_used_at": None,
    }


def test_feed_status_delega_en_el_servicio(db, monkeypatch):
    import app.services.calendar_feed_service as cfs

    row = SimpleNamespace(
        scope="watchlist",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        last_used_at=None,
    )
    monkeypatch.setattr(cfs, "active_token", lambda db_: row)
    out = calendar_feed_status(db=db)
    assert out["active"] is True
    assert out["scope"] == "watchlist"
    assert "token" not in out  # el estado nunca revela el token


def test_feed_create_scope_invalido_es_422(db):
    with pytest.raises(HTTPException) as exc:
        calendar_feed_create(FeedCreate(scope="todo"), db=db)
    assert exc.value.status_code == 422


def test_feed_create_devuelve_el_token_una_vez(db, monkeypatch):
    import app.services.calendar_feed_service as cfs

    row = SimpleNamespace(
        scope="followed",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        last_used_at=None,
    )
    monkeypatch.setattr(cfs, "create_token", lambda db_, scope: ("gfc_secreto", row))
    out = calendar_feed_create(FeedCreate(scope="followed"), db=db)
    assert out["token"] == "gfc_secreto"
    assert out["path"] == "/api/calendar/feed/gfc_secreto.ics"
    assert out["active"] is True


def test_feed_revoke_devuelve_cuantos(db, monkeypatch):
    import app.services.calendar_feed_service as cfs

    monkeypatch.setattr(cfs, "revoke_tokens", lambda db_: 2)
    assert calendar_feed_revoke(db=db) == {"revoked": 2}


def test_feed_publico_nombre_mal_formado_es_404():
    with pytest.raises(HTTPException) as exc:
        calendar_feed_public("sin-prefijo.ics")
    assert exc.value.status_code == 404


def test_feed_publico_token_desconocido_es_404(monkeypatch):
    import app.services.calendar_feed_service as cfs

    monkeypatch.setattr(cfs, "feed_for_token", lambda db_, token: None)
    with pytest.raises(HTTPException) as exc:
        calendar_feed_public("gfc_desconocido.ics")
    assert exc.value.status_code == 404


def test_feed_publico_devuelve_ics_con_cabeceras(monkeypatch):
    import app.services.calendar_feed_service as cfs

    monkeypatch.setattr(cfs, "feed_for_token", lambda db_, token: "BEGIN:VCALENDAR\nEND:VCALENDAR")
    resp = calendar_feed_public("gfc_valido.ics")
    assert resp.media_type == "text/calendar; charset=utf-8"
    assert resp.headers["X-Robots-Tag"] == "noindex"
    assert resp.headers["Referrer-Policy"] == "no-referrer"


def test_catalysts_deadline_conserva_eventos_locales(db, monkeypatch):
    """NASDAQ/SEC lentos no retienen la pagina: parcial explicito y lo
    local (dividendos guardados) se sigue mostrando."""
    import app.api.routes.calendar as calendar_route

    _fake_catalyst_common(monkeypatch, {"ACME"}, {"ACME"}, set(), set())
    monkeypatch.setattr(
        catalyst_service, "upcoming_dividend_records",
        lambda *_: [{"ticker": "ACME", "pay_date": "2026-03-05", "source": "fmp"}],
    )
    monkeypatch.setattr(calendar_route, "CATALYSTS_SOURCES_BUDGET_S", 0.05)

    async def slow(*args, **kwargs):
        await asyncio.sleep(5)
        return {"status": "ok", "events": [], "errors": []}

    monkeypatch.setattr(earnings_connector, "fetch_earnings_range", slow)
    monkeypatch.setattr(earnings_connector, "fetch_dividends_range", slow)
    monkeypatch.setattr(catalyst_service, "fetch_filing_deadlines", slow)
    out = asyncio.run(catalysts_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 14), db=db))
    assert out["status"] == "partial"
    assert out["incomplete_sources"] == ["earnings", "dividends", "filings"]
    assert [e["type"] for e in out["events"]] == ["dividend_payment"]
    assert out["desde"] == "2026-03-01" and out["hasta"] == "2026-03-14"


def test_catalysts_deadline_alcance_es_hueco_fechado(db, monkeypatch):
    """BD lenta al leer cartera/watchlist: unavailable con rango, nunca
    un falso "sin cartera / 0 eventos" ok."""
    import time

    import app.api.routes.calendar as calendar_route

    monkeypatch.setattr(calendar_route, "CATALYSTS_SCOPE_BUDGET_S", 0.05)
    monkeypatch.setattr(
        catalyst_service, "held_tickers",
        lambda db_: (time.sleep(0.3), ({"ACME"}, {"ACME"}))[1],
    )
    out = asyncio.run(catalysts_calendar(desde=date(2026, 3, 1), hasta=date(2026, 3, 14), db=db))
    assert out["status"] == "unavailable"
    assert out["events"] == [] and out["count"] == 0
    assert out["desde"] == "2026-03-01" and out["hasta"] == "2026-03-14"
    assert out["incomplete_sources"] == ["earnings", "dividends", "filings"]
