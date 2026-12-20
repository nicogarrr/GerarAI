"""GET /api/propicks/radar/opportunities: paginación, filtros y cobertura."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import propicks_radar as radar_module
from app.core.database import Base, get_db
from app.models import (
    CalculatedMetric,
    Company,
    FinancialFact,
    MarketPrice,
    ProPickCandidate,
    ProPickRun,
    Tenant,
    WatchItem,
)
from app.services.propicks_radar_store import FORMULA_VERSION, save_snapshot

NOW = datetime(2026, 10, 30, 22, 0, tzinfo=UTC)


def _quality_summary(evaluated: int, passed: int) -> dict:
    """Desglose esperado del filtro de calidad para las filas base del fixture.

    Sin FCF ni metricas, los 7 motivos saltan en cada fila excluida
    (by_reason cuenta empresas por motivo; evaluated/passed/excluded son
    particion exacta)."""
    reasons = [
        "fcf_not_positive_and_growing", "fcf_periods_not_comparable",
        "fundamentals_stale_or_missing", "leverage_missing_or_high",
        "liquidity_missing_or_low", "market_cap_missing_or_low",
        "quality_funnel_not_passed",
    ]
    excluded = evaluated - passed
    return {"evaluated": evaluated, "passed": passed, "excluded": excluded,
            "by_reason": dict.fromkeys(reasons, excluded)}

def _payload(level: int, *, status: str = "ok") -> dict:
    if status != "ok":
        return {"status": status, "reason": "stale"}
    current = {"level": level, "status": "forming", "signal_date": "2026-10-29",
               "close": 91.5, "zone": {"label": f"{level}X DCA"}}
    return {"status": "ok", "formula_version": FORMULA_VERSION, "price_verified": True,
            "price_date": "2026-10-29", "source": "yfinance",
            "current": current, "confirmed": {"level": 4 if level == 4 else 1,
                                             "period": "2026-09", "signal_date": "2026-09-30"},
            "clear_price_signal": level == 4}


@pytest.fixture
def db_session(monkeypatch):
    # Fecha fija: la vigencia de un snapshot (regla >3 días) depende de
    # date.today(); sin esto el test se rompería al correrlo otra semana.
    class _FixedDate(date):
        @classmethod
        def today(cls) -> date:
            return date(2026, 10, 31)

    monkeypatch.setattr(radar_module, "date", _FixedDate)
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    # 25 empresas ok (niveles variados) + 1 inválida + 1 sin snapshot.
    for cid in range(1, 27):
        db.add(Company(id=cid, ticker=f"T{cid:02d}", name=f"Co {cid}", exchange="NASDAQ",
                       currency="USD", sector="Technology" if cid % 2 else "Energy",
                       industry="Test", company_type="large_cap", valuation_model="dcf"))
    db.add(Company(id=99, ticker="NOSNAP", name="Sin snapshot", exchange="NASDAQ",
                   currency="USD", sector="Technology", industry="Test",
                   company_type="large_cap", valuation_model="dcf"))
    # El universo = empresas con al menos un precio persistido (27 aquí).
    for cid in list(range(1, 27)) + [99]:
        db.add(MarketPrice(company_id=cid, date=NOW.date(), open=1, high=1, low=1,
                           close=1, adj_close=1, volume=1, quote_currency="USD", source="test"))
    db.commit()
    for cid in range(1, 26):
        save_snapshot(db, cid, _payload(4 if cid <= 3 else (3 if cid <= 10 else 1)), now=NOW)
    save_snapshot(db, 26, _payload(0, status="invalid"), now=NOW)
    db.add(WatchItem(tenant_id=1, symbol="T01"))
    db.commit()

    return db


@pytest.fixture
def client(db_session):
    app = FastAPI()
    app.include_router(radar_module.router, prefix="/api/propicks")

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def test_pagination_20_per_page_and_counts(client):
    page1 = client.get("/api/propicks/radar/opportunities").json()
    assert page1["page_size"] == 20
    assert len(page1["items"]) == 20
    assert page1["total"] == 25
    assert page1["has_more"] is True
    page2 = client.get("/api/propicks/radar/opportunities", params={"page": 2}).json()
    assert len(page2["items"]) == 5
    assert page2["has_more"] is False
    # Nivel 4 primero (orden por nivel desc, ticker).
    assert [i["level"] for i in page1["items"][:3]] == [4, 4, 4]
    assert page1["counts_by_level"] == {"4": 3, "3": 7, "1": 15}
    # Cobertura honesta: la inválida cuenta aparte; NOSNAP no está evaluada.
    # La empresa 26 caducó en el barrido (invalid/reason=stale): cuenta
    # como caducada, no como inválida.
    assert page1["coverage"] == {"universe": 27, "evaluated": 26, "ok": 25, "invalid": 0,
                                        "stale": 1, "implausible": 0, "penny": 0,
                                        "not_evaluated": 1, "outside_universe": 0,
                                        "latest_scan_date": "2026-10-30",
                                        "latest_price_date": "2026-10-29"}
    assert page1["excluded"] == {"quality": None, "quality_base": None, "quality_summary": None,
                                 "implausible": 0, "penny": 0, "quality_fallback": False}
    row = page1["items"][0]
    assert row["formula_version"] == FORMULA_VERSION
    assert row["status"] == "forming"
    assert row["confirmed_level"] == 4
    assert row["signal_date"] == "2026-10-29"
    assert row["source"] == "yfinance"
    assert row["clear_price_signal"] is True
    assert row["scan_date"] == "2026-10-30"


def test_level_and_sector_filters(client):
    only4 = client.get("/api/propicks/radar/opportunities", params={"level": 4}).json()
    assert only4["total"] == 3
    assert {i["level"] for i in only4["items"]} == {4}
    energy = client.get("/api/propicks/radar/opportunities", params={"sector": "Energy"}).json()
    assert energy["total"] == 12
    assert {i["sector"] for i in energy["items"]} == {"Energy"}
    assert set(client.get("/api/propicks/radar/opportunities").json()["sectors"]) == {"Energy", "Technology"}
    # La cobertura es global: no baja al filtrar por sector.
    assert energy["coverage"]["ok"] == 25
    assert energy["total"] == 12


def test_outside_tracked_excludes_watchlist(client):
    # Sin contexto de tenant en dev, WatchItem(tenant_id=1) es visible (legacy
    # unscoped): el filtro excluye T01 y no inventa pertenencia.
    res = client.get("/api/propicks/radar/opportunities", params={"outside_tracked": True}).json()
    assert res["total"] == 24
    assert "T01" not in {i["ticker"] for i in res["items"]}
    assert res["counts_by_level"]["4"] == 2


def test_post_scan_enqueues_actor(client, db_session, monkeypatch):
    from app.workers import dramatiq_app

    db_session.info["tenant_id"] = 1
    db_session.info["user_id"] = "ops"
    sent = {}

    class _Msg:
        message_id = "msg-1"

    def _send(**kwargs):
        sent.update(kwargs)
        return _Msg()

    monkeypatch.setattr(dramatiq_app.propicks_radar_scan, "send", _send)
    res = client.post("/api/propicks/radar/scan")
    assert res.status_code == 202
    assert res.json() == {"status": "queued", "broker_message_id": "msg-1"}
    assert sent == {"tenant_id": 1, "user_id": "ops"}


def test_post_scan_sin_tenant_devuelve_400(client):
    # Sin contexto firmado el actor rechaza el mensaje siempre (ValueError en
    # _session): la ruta lo corta antes con 400 en vez de encolar un muerto.
    res = client.post("/api/propicks/radar/scan")
    assert res.status_code == 400


def test_actor_is_registered_on_computed_queue():
    import dramatiq

    from app.workers.dramatiq_app import propicks_radar_scan

    assert isinstance(propicks_radar_scan, dramatiq.Actor)
    assert propicks_radar_scan.queue_name == "computed"
    # Radar sin outbox: no comparte la cola de alertas del evaluador DCA.
    assert propicks_radar_scan.queue_name != "alerts"


def test_stale_scan_is_not_an_opportunity(client, db_session):
    # Scan antiguo y NINGUNA corrida nueva: el snapshot viejo deja de ser
    # vigente (cuenta en coverage.stale, no aparece como oportunidad).
    save_snapshot(db_session, 99, _payload(4), now=datetime(2026, 10, 10, 22, 0, tzinfo=UTC))
    db_session.commit()
    res = client.get("/api/propicks/radar/opportunities").json()
    assert "NOSNAP" not in {i["ticker"] for i in res["items"]}
    assert res["total"] == 25
    assert res["coverage"] == {"universe": 27, "evaluated": 27, "ok": 25, "invalid": 0,
                               "stale": 2, "implausible": 0, "penny": 0,
                               "not_evaluated": 0, "outside_universe": 0,
                               "latest_scan_date": "2026-10-30",
                               "latest_price_date": "2026-10-29"}


def test_snapshot_at_three_days_is_still_fresh(client, db_session):
    # Frontera de la regla (>3 sesiones laborables): sigue vigente.
    payload = _payload(2)
    payload["price_date"] = payload["current"]["signal_date"] = "2026-10-28"
    save_snapshot(db_session, 99, payload, now=datetime(2026, 10, 28, 22, 0, tzinfo=UTC))
    db_session.commit()
    res = client.get("/api/propicks/radar/opportunities").json()
    assert "NOSNAP" in {i["ticker"] for i in res["items"]}
    # Solo la caducada del fixture; NOSNAP a 3 sesiones sigue vigente.
    assert res["coverage"]["stale"] == 1


def test_recent_scan_does_not_refresh_a_six_day_old_close(client, db_session):
    # Consulta del 31, corrida del 28 y cierre del 25: el cierre tiene
    # 5 sesiones laborables, fuera de la ventana de tres.
    payload = _payload(4)
    payload["price_date"] = payload["current"]["signal_date"] = "2026-10-25"
    save_snapshot(db_session, 99, payload, now=NOW - timedelta(days=2))
    res = client.get("/api/propicks/radar/opportunities", params={"level": 4}).json()
    assert res["coverage"] == {"universe": 27, "evaluated": 27, "ok": 25, "invalid": 0,
                               "stale": 2, "implausible": 0, "penny": 0,
                               "not_evaluated": 0, "outside_universe": 0,
                               "latest_scan_date": "2026-10-30",
                               "latest_price_date": "2026-10-29"}
    assert res["total"] == res["counts_by_level"]["4"] == 3
    assert "NOSNAP" not in {i["ticker"] for i in res["items"]}


def test_incoherent_snapshots_do_not_count_as_opportunities(client, db_session):
    for close, price_day, signal_day in [
        (0, "2026-10-29", "2026-10-29"), ("0", "2026-10-29", "2026-10-29"),
        (None, "2026-10-29", "2026-10-29"), (True, "2026-10-29", "2026-10-29"),
        (-1, "2026-10-29", "2026-10-29"), (45, None, "2026-10-29"),
        (45, "2026-10-29", "2026-10-28"), (45, "2026-02-31", "2026-02-31"),
        (45, "2026-10-31", "2026-10-31"),  # posterior al barrido del 30
    ]:
        payload = _payload(4)
        payload["price_date"] = price_day
        payload["current"].update(close=close, signal_date=signal_day)
        save_snapshot(db_session, 99, payload, now=NOW)
        res = client.get("/api/propicks/radar/opportunities", params={"level": 4}).json()
        # La incoherente es la única inválida; la del fixture es caducada.
        assert res["coverage"]["invalid"] == 1, (close, price_day, signal_day)
        assert res["coverage"]["stale"] == 1, (close, price_day, signal_day)
        assert res["total"] == res["counts_by_level"]["4"] == 3
        assert "NOSNAP" not in {i["ticker"] for i in res["items"]}


def test_subcent_close_is_penny_stock_excluded_and_counted(client, db_session):
    # Un cierre de 0,0011 es una penny stock: no se lista como oportunidad
    # DCA ni con calidad apagada; se excluye y se cuenta para que la
    # cobertura cuadre (ok+invalid+stale+implausible+penny = evaluated).
    prior = _payload(1)
    prior.pop("price_date")
    save_snapshot(db_session, 99, prior, now=NOW - timedelta(days=1))
    payload = _payload(4)
    payload["current"]["close"] = 0.0011
    save_snapshot(db_session, 99, payload, now=NOW)
    res = client.get("/api/propicks/radar/opportunities", params={"level": 4}).json()
    assert "NOSNAP" not in {i["ticker"] for i in res["items"]}
    assert res["coverage"]["penny"] == 1
    assert res["excluded"]["penny"] == 1
    cov = res["coverage"]
    assert cov["ok"] + cov["invalid"] + cov["stale"] + cov["implausible"] + cov["penny"] == cov["evaluated"]
    assert res["as_of"] == "2026-10-31"


def test_bad_confirmation_keeps_the_close_but_never_promotes_a_clear_signal(client, db_session):
    for confirmation in [
        [{"level": 4}],
        {"level": 4, "signal_date": "2026-10-30"},  # posterior al cierre
        {"level": 4, "signal_date": "2026-09-30", "period": "2026-08"},
        {"level": 1, "signal_date": "2026-09-30"},
    ]:
        payload = _payload(4)
        payload["confirmed"] = confirmation
        save_snapshot(db_session, 99, payload, now=NOW)
        res = client.get("/api/propicks/radar/opportunities", params={"level": 4}).json()
        row = next(item for item in res["items"] if item["ticker"] == "NOSNAP")
        assert row["close"] == 91.5 and row["clear_price_signal"] is False
        assert row["confirmed_level"] in (None, 1)


def test_quality_clear_filter(client, db_session):
    # QUAL tiene todos los inputs quality-v1; el resto no (nunca pasan por defecto).
    db_session.add(Company(id=50, ticker="QUAL", name="Quality Co", exchange="NASDAQ",
                           currency="USD", sector="Technology", industry="Test",
                           company_type="large_cap", valuation_model="dcf"))
    day = date(2026, 10, 30)
    for i in range(20):
        db_session.add(MarketPrice(company_id=50, date=day - timedelta(days=i), open=100,
                                   high=100, low=100, close=100, adj_close=100,
                                   volume=200_000, quote_currency="USD", source="test"))
    run = ProPickRun(tenant_id=1, as_of=datetime(2026, 10, 30, tzinfo=UTC),
                     status="completed", funnel_version="v1")
    db_session.add(run)
    db_session.flush()
    db_session.add(ProPickCandidate(tenant_id=1, run_id=run.id, company_id=50, passed=True))
    db_session.add(CalculatedMetric(tenant_id=1, company_id=50, metric="net_debt_to_ebitda",
                                    value=1.5, period="2025-FY", formula="test"))
    db_session.add(CalculatedMetric(tenant_id=1, company_id=50, metric="market_cap",
                                    value=2_000_000_000, period="2026-10-30", formula="test"))
    db_session.add(FinancialFact(tenant_id=1, company_id=50, metric="free_cash_flow",
                                 value=120, unit="USD", period="2025-FY", fiscal_year=2025,
                                 filed=date(2026, 10, 15)))
    db_session.add(FinancialFact(tenant_id=1, company_id=50, metric="free_cash_flow",
                                 value=100, unit="USD", period="2024-FY", fiscal_year=2024,
                                 filed=date(2025, 3, 1)))
    db_session.commit()
    save_snapshot(db_session, 50, _payload(4), now=NOW)
    db_session.commit()

    res = client.get("/api/propicks/radar/opportunities").json()
    qual = next(i for i in res["items"] if i["ticker"] == "QUAL")
    assert qual["quality"]["passed"] is True
    other = next(i for i in res["items"] if i["ticker"] == "T02")
    assert other["quality"]["passed"] is False

    clear = client.get("/api/propicks/radar/opportunities", params={"quality": "clear"}).json()
    assert {i["ticker"] for i in clear["items"]} == {"QUAL"}
    assert clear["total"] == 1
    # Las excluidas por calidad/liquidez se cuentan para explicarlo.
    assert clear["excluded"] == {"quality": 25, "quality_base": 26, "quality_fallback": False,
                                 "implausible": 0, "penny": 0,
                                 "quality_summary": _quality_summary(26, 1)}

    assert client.get("/api/propicks/radar/opportunities",
                      params={"quality": "bogus"}).status_code == 422


def test_quality_clear_que_excluye_a_todas_no_las_lista_igualmente(client):
    # Regresion: con el filtro activado se listaban las 786 vigentes
    # aunque ninguna superara calidad («filtro» que no filtraba). Ahora
    # la lista queda vacia y los conteos explican por que; quitar el
    # filtro sigue mostrando el barrido.
    clear = client.get("/api/propicks/radar/opportunities",
                       params={"quality": "clear"}).json()
    assert clear["coverage"]["ok"] == 25
    assert clear["total"] == 0
    assert clear["items"] == []
    assert clear["excluded"] == {"quality": 25, "quality_base": 25, "quality_fallback": False,
                                  "implausible": 0, "penny": 0,
                                  "quality_summary": _quality_summary(25, 0)}
    sin_filtro = client.get("/api/propicks/radar/opportunities").json()
    assert sin_filtro["total"] == 25


def test_quality_solo_se_calcula_para_la_pagina(client, monkeypatch):
    # Regresión /dca: el overlay de calidad se calculaba para todo el
    # barrido antes de paginar y la vista no terminaba de cargar. Sin
    # filtro de calidad solo debe pedirse para las 20 filas visibles.
    llamadas: list[list[int]] = []
    original = radar_module.quality_for_companies

    def _espia(db, company_ids, *, as_of):
        llamadas.append(list(company_ids))
        return original(db, company_ids, as_of=as_of)

    monkeypatch.setattr(radar_module, "quality_for_companies", _espia)
    res = client.get("/api/propicks/radar/opportunities").json()
    assert len(res["items"]) == 20
    assert len(llamadas) == 1
    assert len(llamadas[0]) == 20
    assert all("_company_id" not in item for item in res["items"])
    # La lista de sectores no colapsa al filtrar por uno de ellos.
    energy = client.get("/api/propicks/radar/opportunities",
                        params={"sector": "Energy"}).json()
    assert set(energy["sectors"]) == {"Energy", "Technology"}

def test_margen_y_sugerido_solo_cuando_hay_dato(client, monkeypatch):
    # Regresión: «0,00 € sugerido en todas, 0 con margen». El margen sale del
    # valor justo canónico (183 frente a cierre 91,5 => 50 %) y el sugerido
    # del reparto del plan; sin dato, null honesto, nunca un cero pintado.
    monkeypatch.setattr(
        radar_module, "_resolve_fair_values",
        lambda db, companies: {1: {"value": 183.0, "currency": "USD",
                                   "as_of": "2026-10-30"}},
    )
    monkeypatch.setattr(
        radar_module, "_build_contribution_split",
        lambda db: {"plan_exists": True, "currency": "EUR", "allocations": [
            {"ticker": "T01", "amount": 120.0},
            {"ticker": "T02", "amount": 0.0},
        ]},
    )
    res = client.get("/api/propicks/radar/opportunities",
                     params={"level": 4}).json()
    by_ticker = {i["ticker"]: i for i in res["items"]}
    assert by_ticker["T01"]["margin_of_safety"] == pytest.approx(0.5)
    assert by_ticker["T01"]["margin_as_of"] == "2026-10-30"
    assert by_ticker["T01"]["suggested_amount"] == 120.0
    assert by_ticker["T01"]["suggested_currency"] == "EUR"
    # T02 está en el plan pero con 0 (recorte/tope): no se pinta «0,00 €».
    assert by_ticker["T02"]["suggested_amount"] is None
    assert by_ticker["T02"]["margin_of_safety"] is None
    assert by_ticker["T03"]["suggested_amount"] is None

def test_margin_never_borrows_a_price_date_or_a_future_valuation(client, monkeypatch):
    monkeypatch.setattr(radar_module, "_resolve_fair_values", lambda db, companies: {
        1: {"value": 183.0, "currency": "USD"},
        2: {"value": 183.0, "currency": "USD", "as_of": "2026-11-01"},
        3: {"value": 183.0, "currency": "USD", "as_of": "2026-02-31"},
    })
    rows = client.get("/api/propicks/radar/opportunities", params={"level": 4}).json()["items"]
    assert len(rows) == 3
    assert all(r["margin_as_of"] is None and r["margin_of_safety"] is None for r in rows)


def test_caida_extrema_precio_ajustado_dudoso_no_encabeza(client, db_session):
    # Regresión 4,5/10: valores caídos 99-100% desde el máximo encabezaban
    # el ranking por profundidad. Una caída >=95% no se publica como
    # oportunidad ni desmarcando calidad: se excluye y se cuenta.
    payload = _payload(4)
    payload["current"]["metrics"] = {"drawdown": 0.999, "sma_gap": 0.99}
    save_snapshot(db_session, 99, payload, now=NOW)
    db_session.commit()
    res = client.get("/api/propicks/radar/opportunities", params={"level": 4}).json()
    assert "NOSNAP" not in {i["ticker"] for i in res["items"]}
    assert res["total"] == 3
    assert res["coverage"]["implausible"] == 1
    assert res["excluded"] == {"quality": None, "quality_base": None, "quality_summary": None,
                               "implausible": 1, "penny": 0, "quality_fallback": False}
    clear = client.get("/api/propicks/radar/opportunities",
                       params={"quality": "clear"}).json()
    assert "NOSNAP" not in {i["ticker"] for i in clear["items"]}
    assert clear["excluded"]["implausible"] == 1


def test_page_beyond_last_returns_last_page_not_empty(client):
    # Página guardada/compartida fuera de rango con candidatos vigentes:
    # se sirve la última página con filas, no un vacío que la vista
    # atribuiría a los filtros.
    res = client.get("/api/propicks/radar/opportunities", params={"page": 99}).json()
    assert res["total"] == 25
    assert res["page"] == 2
    assert len(res["items"]) == 5
    assert res["has_more"] is False


def test_sector_filter_ignores_case_and_spaces(client):
    res = client.get("/api/propicks/radar/opportunities",
                     params={"sector": " technology "}).json()
    assert res["total"] > 0
    assert {i["sector"] for i in res["items"]} == {"Technology"}


def test_only_hydrates_full_companies_for_visible_radar_page(client, db_session):
    full_amounts = []

    def observe(_conn, _cursor, statement, params, _context, _many):
        if "SELECT companies.id, companies.ticker" in statement and "companies.industry" in statement:
            full_amounts.append(len(params))

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", observe)
    try:
        page = client.get("/api/propicks/radar/opportunities", params={"page": 2})
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert page.status_code == 200
    assert page.json()["total"] == 25
    assert len(page.json()["items"]) == 5
    assert full_amounts == [5]


def test_auto_relax_reuses_projection_only_for_implicit_quality(client, monkeypatch):
    url = "/api/propicks/radar/opportunities"
    filters = {"q": "T", "level": 4, "sector": "Technology", "outside_tracked": True}
    strict = client.get(url, params={**filters, "quality": "clear"}).json()
    assert strict["total"] == 0
    assert "auto_relaxed_quality_count" not in strict
    expected = client.get(url, params=filters).json()
    assert [row["ticker"] for row in expected["items"]] == ["T03"]
    original = radar_module.latest_public_signals
    projections = []

    def spy(*args, **kwargs):
        projections.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(radar_module, "latest_public_signals", spy)
    actual = client.get(url, params={**filters, "quality": "clear", "auto_relax_quality": True}).json()
    assert actual.pop("auto_relaxed_quality_count") == strict["excluded"]["quality"]
    assert actual == expected
    assert len(projections) == 1
