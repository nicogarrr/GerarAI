from datetime import UTC, date, datetime

from sqlalchemy import select

from app.core.database import SessionLocal, init_db
from app.models import Company, EarningsDate, WatchItem
from app.services.earnings_dates_service import (
    followed_calendar,
    merge_candidate,
    refresh_earnings_dates,
)

TODAY = date(2026, 10, 19)


def test_merge_same_date_keeps_nasdaq_session_and_yahoo_confirmation():
    row = merge_candidate(
        {"date": date(2026, 10, 20), "estimate": False},
        {"date": date(2026, 10, 20), "session": "after_market", "fiscal": "Sep/2026"},
    )
    assert row["source"] == "nasdaq+yahoo" and row["confirmed"] is True
    assert row["session"] == "after_market" and row["fiscal"] == "Sep/2026"


def test_merge_disagreement_prefers_yahoo_and_drops_session():
    row = merge_candidate(
        {"date": date(2026, 10, 21), "estimate": True},
        {"date": date(2026, 10, 20), "session": "after_market", "fiscal": "Sep/2026"},
    )
    assert row["source"] == "yahoo" and row["confirmed"] is False and row["session"] is None


def test_merge_disagreement_with_yahoo_non_estimate_is_not_confirmed():
    """NVDA 19-oct-2026: Yahoo 17-nov (estimate=False) vs NASDAQ 18-nov: al
    menos una fuente proyecta, luego la fecha no puede exhibirse confirmada."""
    row = merge_candidate(
        {"date": date(2026, 11, 17), "estimate": False},
        {"date": date(2026, 11, 18), "session": None, "fiscal": None},
    )
    assert row["source"] == "yahoo" and row["confirmed"] is False
    assert "NASDAQ publica otra fecha" in row["label"]


def test_merge_nasdaq_only_has_unknown_confirmation_and_none_when_empty():
    row = merge_candidate(None, {"date": date(2026, 10, 20), "session": None, "fiscal": None})
    assert row["confirmed"] is None and row["source"] == "nasdaq"
    assert merge_candidate(None, None) is None


def _tenant_with_watch(db, tickers):
    from uuid import uuid4

    from app.models import Tenant

    uid = uuid4().hex[:6].upper()
    tenant = Tenant(external_id=f"ed-{uid}", name=uid)
    db.add(tenant)
    db.flush()
    names = {}
    for base in tickers:
        ticker = f"{base}{uid}" if not base.endswith(".L") else f"{base[:-2]}{uid}.L"
        names[base] = ticker
        db.add(Company(ticker=ticker, name=f"{ticker} Inc", exchange="LSE" if ticker.endswith(".L") else "NYSE",
                       currency="GBX" if ticker.endswith(".L") else "USD",
                       company_type="research_candidate", valuation_model="unassigned"))
        db.add(WatchItem(symbol=ticker, company=ticker, tenant_id=tenant.id))
    db.commit()
    db.info["tenant_id"] = tenant.id
    return names


def test_refresh_writes_rows_keeps_manual_and_reports_missing():
    init_db()
    db = SessionLocal()
    try:
        n = _tenant_with_watch(db, ["ZQA", "ZQB", "ZQC.L"])
        db.add(EarningsDate(ticker=n["ZQC.L"], event_date=date(2026, 10, 28), source="manual",
                            source_label="Comunicado", source_url="https://example.test/rns"))
        db.commit()
        result = refresh_earnings_dates(
            db, today=TODAY,
            yahoo_fetcher=lambda syms: {n["ZQA"]: {"date": date(2026, 10, 20), "estimate": False}},
            nasdaq_fetcher=lambda tickers, today: {},
        )
        assert result["followed"] == 3 and result["written"] == 1
        assert result["without_date"] == [n["ZQB"]]
        cal = followed_calendar(
            db, TODAY, date(2026, 12, 31), now=datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
        )
        by = {e["ticker"]: e for d in cal["days"] for e in d["events"]}
        assert by[n["ZQA"]]["confirmed"] is True and by[n["ZQA"]]["session"] is None
        assert by[n["ZQC.L"]]["source_url"] == "https://example.test/rns"
        assert cal["without_date_in_range"] == [n["ZQB"]]
        assert cal["stale_date_in_range"] == []
    finally:
        db.rollback()
        db.close()


def test_refresh_ends_read_transaction_before_network():
    """Las fuentes de red se llaman sin transaccion abierta.

    Con 353 empresas el refresco tarda mas que idle_in_transaction_session_timeout
    y Postgres mataba la conexion (3-dic-2026). El fetcher comprueba que la
    lectura de `followed` ya cerro su transaccion.
    """
    init_db()
    db = SessionLocal()
    try:
        n = _tenant_with_watch(db, ["ZQN"])
        seen: list[bool] = []

        def yahoo(syms):
            seen.append(db.in_transaction())
            return {n["ZQN"]: {"date": date(2026, 10, 20), "estimate": False}}

        refresh_earnings_dates(
            db, today=TODAY, yahoo_fetcher=yahoo, nasdaq_fetcher=lambda tickers, today: {}
        )
        assert seen == [False]
    finally:
        db.rollback()
        db.close()


def test_market_timezone_and_yahoo_day_in_market_zone():
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    from app.services.earnings_dates_service import market_timezone

    assert market_timezone("CB") == "America/New_York"
    assert market_timezone("7203.T") == "Asia/Tokyo"
    assert market_timezone("CGEO.L") == "Europe/London"
    assert market_timezone("BRK.B") == "America/New_York"
    assert market_timezone("XYZ.QQ") is None
    # 5-nov 00:00 JST es 4-nov 15:00 UTC: el dia correcto es el 5.
    raw = int(datetime(2026, 11, 4, 15, 0, tzinfo=UTC).timestamp())
    assert datetime.fromtimestamp(raw, ZoneInfo("Asia/Tokyo")).date() == date(2026, 11, 5)
    assert datetime.fromtimestamp(raw, UTC).date() == date(2026, 11, 4)


def test_stale_automatic_dates_are_omitted_but_manual_stays():
    from datetime import UTC, datetime, timedelta

    from app.core.local_date import local_today

    init_db()
    db = SessionLocal()
    try:
        n = _tenant_with_watch(db, ["ZSA", "ZSB"])
        old = datetime.now(UTC) - timedelta(days=5)
        # Fechas relativas a hoy: con 2-3 nov 2026 fijos el test caducó el 3 nov
        # (una fecha ya pasada no es «caducada», es pasada).
        today = local_today()
        db.add(EarningsDate(ticker=n["ZSA"], event_date=today + timedelta(days=1), source="yahoo",
                            source_label="Yahoo", fetched_at=old))
        db.add(EarningsDate(ticker=n["ZSB"], event_date=today + timedelta(days=2), source="manual",
                            source_label="Comunicado", fetched_at=old))
        db.commit()
        cal = followed_calendar(db, today, today + timedelta(days=29))
        tickers = {e["ticker"] for d in cal["days"] for e in d["events"]}
        assert n["ZSA"] not in tickers and n["ZSA"] in cal["without_date_in_range"]
        assert n["ZSB"] in tickers
        # Caducada no es lo mismo que sin fecha: se marca aparte para no decir "sin publicar".
        assert cal["stale_date_in_range"] == [n["ZSA"]]
    finally:
        db.rollback()
        db.close()


def test_followed_companies_are_scoped_to_the_tenant():
    from app.models import Tenant
    from app.services.earnings_dates_service import followed_companies

    init_db()
    db = SessionLocal()
    try:
        ta, tb = Tenant(external_id="ed-ta", name="A"), Tenant(external_id="ed-tb", name="B")
        db.add_all([ta, tb])
        db.flush()
        for t in ("ZTA", "ZTB"):
            if db.scalar(select(Company).where(Company.ticker == t)) is None:
                db.add(Company(ticker=t, name=t, exchange="NYSE", currency="USD",
                               company_type="research_candidate", valuation_model="unassigned"))
        db.add_all([
            WatchItem(symbol="ZTA", company="A", tenant_id=ta.id),
            WatchItem(symbol="ZTB", company="B", tenant_id=tb.id),
        ])
        db.commit()
        db.info["tenant_id"] = ta.id
        assert "ZTA" in followed_companies(db) and "ZTB" not in followed_companies(db)
        db.info["tenant_id"] = tb.id
        assert "ZTB" in followed_companies(db) and "ZTA" not in followed_companies(db)
    finally:
        db.rollback()
        db.close()


def test_fetch_yahoo_dates_uses_a_real_client_without_reopening_it(monkeypatch):
    """Regresion: `with client:` tras haber usado el cliente lanzaba RuntimeError."""
    from datetime import UTC, datetime

    import httpx

    from app.services import earnings_dates_service as svc

    raw = int(datetime(2026, 10, 20, 20, 0, tzinfo=UTC).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        body = {"quoteSummary": {"result": [{"calendarEvents": {"earnings": {
            "earningsDate": [{"raw": raw}], "isEarningsDateEstimate": False}}}]}}
        return httpx.Response(200, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    client.get("https://fc.yahoo.com")  # el cliente ya se ha usado, como en produccion
    monkeypatch.setattr(svc, "_yahoo_session", lambda: (client, "crumb"))
    monkeypatch.setattr(svc, "YAHOO_PAUSE_S", 0)
    out = svc.fetch_yahoo_dates({"CB": "CB"})
    assert out == {"CB": {"date": date(2026, 10, 20), "estimate": False}}
    assert client.is_closed


def test_is_fresh_expires_automatic_rows_only():
    from datetime import UTC, datetime, timedelta

    from app.services.earnings_dates_service import is_fresh

    now = datetime(2026, 10, 19, 12, tzinfo=UTC)
    old = now - timedelta(days=4)
    assert not is_fresh(EarningsDate(ticker="X", event_date=date(2026, 11, 1), source="yahoo", fetched_at=old), now)
    assert is_fresh(EarningsDate(ticker="X", event_date=date(2026, 11, 1), source="yahoo", fetched_at=now), now)
    assert is_fresh(EarningsDate(ticker="X", event_date=date(2026, 11, 1), source="manual", fetched_at=old), now)


def test_followed_calendar_keeps_history_without_hiding_next_date_or_ghosts():
    from datetime import UTC, datetime, timedelta

    init_db()
    db = SessionLocal()
    try:
        n = _tenant_with_watch(db, ["ZHA", "ZHB", "ZHC", "ZHD"])
        now = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
        old = now - timedelta(days=9)
        fresh = now - timedelta(hours=1)
        # ZHA: ultimo resultado confirmado (pasado, sin renovar) + proxima fecha vigente.
        db.add(EarningsDate(ticker=n["ZHA"], event_date=date(2026, 10, 15), source="yahoo",
                            source_label="Yahoo", confirmed=True, fetched_at=old))
        db.add(EarningsDate(ticker=n["ZHA"], event_date=date(2027, 1, 20), source="yahoo",
                            source_label="Yahoo", confirmed=False, fetched_at=fresh))
        # ZHB: solo historia confirmada -> aparece, pero sigue "sin fecha" (no hay proxima).
        db.add(EarningsDate(ticker=n["ZHB"], event_date=date(2026, 10, 19), source="nasdaq+yahoo",
                            source_label="N+Y", confirmed=True, fetched_at=old))
        # ZHC: pasada estimada/desconocida = fantasma, no se muestra como publicada.
        db.add(EarningsDate(ticker=n["ZHC"], event_date=date(2026, 10, 16), source="yahoo",
                            source_label="Yahoo", confirmed=False, fetched_at=old))
        db.add(EarningsDate(ticker=n["ZHD"], event_date=date(2026, 10, 17), source="nasdaq",
                            source_label="N", confirmed=None, fetched_at=old))
        db.commit()
        cal = followed_calendar(db, date(2026, 10, 14), date(2027, 1, 31), now=now)
        events = [e for d in cal["days"] for e in d["events"]]
        by = {}
        for e in events:
            by.setdefault(e["ticker"], []).append(e["date"])
        assert by[n["ZHA"]] == ["2026-10-15", "2027-01-20"]
        assert by[n["ZHB"]] == ["2026-10-19"]
        assert n["ZHC"] not in by and n["ZHD"] not in by
        assert cal["without_date_in_range"] == sorted([n["ZHB"], n["ZHC"], n["ZHD"]])
    finally:
        db.rollback()
        db.close()


def test_followed_calendar_manual_wins_per_side_and_default_horizon_unchanged():
    from datetime import UTC, datetime, timedelta

    init_db()
    db = SessionLocal()
    try:
        n = _tenant_with_watch(db, ["ZMA"])
        now = datetime(2026, 10, 21, 12, 0, tzinfo=UTC)
        fresh = now - timedelta(hours=1)
        db.add(EarningsDate(ticker=n["ZMA"], event_date=date(2026, 10, 25), source="yahoo",
                            source_label="Yahoo", confirmed=False, fetched_at=fresh))
        db.add(EarningsDate(ticker=n["ZMA"], event_date=date(2026, 10, 28), source="manual",
                            source_label="Comunicado", fetched_at=now - timedelta(days=30)))
        db.commit()
        cal = followed_calendar(db, date(2026, 10, 21), date(2026, 12, 20), now=now)
        dates = [e["date"] for d in cal["days"] for e in d["events"] if e["ticker"] == n["ZMA"]]
        assert dates == ["2026-10-28"]
        assert cal["without_date_in_range"] == []
    finally:
        db.rollback()
        db.close()


def test_followed_calendar_same_day_rows_prefer_the_one_with_session_not_row_order():
    """Prod tiene filas duplicadas ticker/fecha: nasdaq+yahoo (con session) y yahoo solo (sin session).
    El calendario muestra UNA fila por lado, y debe ser la que tiene session aunque la otra se insertara antes."""
    from datetime import UTC, datetime, timedelta

    init_db()
    db = SessionLocal()
    try:
        n = _tenant_with_watch(db, ["ZSA", "ZSB", "ZSC"])
        now = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
        fresh = now - timedelta(hours=1)
        old = now - timedelta(days=9)
        # ZSA futuro: la fila SIN session se inserta primero (id menor) y su source ordena antes (el orden del empate no es un criterio).
        db.add(EarningsDate(ticker=n["ZSA"], event_date=date(2026, 11, 12), source="aaa-sin-session",
                            source_label="Yahoo", confirmed=True, fetched_at=fresh))
        db.add(EarningsDate(ticker=n["ZSA"], event_date=date(2026, 11, 12), source="zzz-con-session",
                            source_label="N+Y", session="pre_market", fiscal_label="Sep/2026", confirmed=True,
                            fetched_at=fresh))
        # ZSB pasado confirmado, mismo caso.
        db.add(EarningsDate(ticker=n["ZSB"], event_date=date(2026, 11, 5), source="aaa-sin-session",
                            source_label="Yahoo", confirmed=True, fetched_at=old))
        db.add(EarningsDate(ticker=n["ZSB"], event_date=date(2026, 11, 5), source="zzz-con-session",
                            source_label="N+Y", session="after_market", confirmed=True, fetched_at=old))
        # ZSC: una manual gana a todo (regla existente), aunque otra tenga session.
        db.add(EarningsDate(ticker=n["ZSC"], event_date=date(2026, 11, 12), source="nasdaq+yahoo",
                            source_label="N+Y", session="pre_market", confirmed=True, fetched_at=fresh))
        db.add(EarningsDate(ticker=n["ZSC"], event_date=date(2026, 11, 12), source="manual",
                            source_label="Comunicado", confirmed=True, fetched_at=fresh))
        db.commit()
        cal = followed_calendar(db, date(2026, 11, 1), date(2026, 12, 31), now=now)
        events = [e for d in cal["days"] for e in d["events"]]
        rows = {(e["ticker"], e["date"]): e for e in events}
        assert len(events) == len(rows) == 3  # sin duplicados ticker/fecha
        a = rows[(n["ZSA"], "2026-11-12")]
        assert (a["session"], a["fiscal_label"], a["source_key"]) == ("pre_market", "Sep/2026", "zzz-con-session")
        b = rows[(n["ZSB"], "2026-11-05")]
        assert (b["session"], b["source_key"]) == ("after_market", "zzz-con-session")
        assert rows[(n["ZSC"], "2026-11-12")]["source_key"] == "manual"
    finally:
        db.rollback()
        db.close()


def test_followed_calendar_same_day_tie_breaks_and_never_crosses_dates():
    from datetime import UTC, datetime, timedelta

    init_db()
    db = SessionLocal()
    try:
        n = _tenant_with_watch(db, ["ZTA", "ZTB", "ZTC", "ZTD"])
        now = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
        fresh = now - timedelta(hours=1)
        old = now - timedelta(days=9)

        def add(t, d, src, **kw):
            kw.setdefault("confirmed", True)
            kw.setdefault("fetched_at", fresh)
            db.add(EarningsDate(ticker=n[t], event_date=d, source=src, source_label=src, **kw))

        # Ambas con session: gana la que ademas trae fiscal_label.
        add("ZTA", date(2026, 11, 12), "aaa", session="pre_market")
        add("ZTA", date(2026, 11, 12), "zzz", session="pre_market", fiscal_label="Sep/2026")
        # Empate total: gana el id menor (la primera insertada), no el orden alfabetico del source.
        add("ZTB", date(2026, 11, 12), "zzz", session="pre_market")
        add("ZTB", date(2026, 11, 12), "aaa", session="pre_market")
        # Fechas distintas: la mas proxima manda aunque la posterior traiga session (no se mezcla entre dias).
        add("ZTC", date(2026, 11, 12), "aaa")
        add("ZTC", date(2026, 11, 20), "zzz", session="pre_market")
        # Pasado, mismo dia: la manual gana a la que tiene session.
        add("ZTD", date(2026, 11, 5), "nasdaq+yahoo", session="after_market", fetched_at=old)
        add("ZTD", date(2026, 11, 5), "manual")
        db.commit()
        cal = followed_calendar(db, date(2026, 11, 1), date(2026, 12, 31), now=now)
        rows = {}
        for d in cal["days"]:
            for e in d["events"]:
                rows.setdefault(e["ticker"], []).append(e)
        assert [(e["date"], e["source_key"]) for e in rows[n["ZTA"]]] == [("2026-11-12", "zzz")]
        assert [(e["date"], e["source_key"]) for e in rows[n["ZTB"]]] == [("2026-11-12", "zzz")]
        assert [(e["date"], e["source_key"], e["session"]) for e in rows[n["ZTC"]]] == [("2026-11-12", "aaa", None)]
        assert [(e["date"], e["source_key"]) for e in rows[n["ZTD"]]] == [("2026-11-05", "manual")]
    finally:
        db.rollback()
        db.close()


def _orphan_setup(db):
    """Dos tenants. A sigue ZZO1/ZZO2 sin ficha Company y ZZC con ficha; B sigue ZZO3 sin ficha. Filas de earnings_dates para ZZO1 y ZZC."""
    from uuid import uuid4

    from app.models import Tenant

    uid = uuid4().hex[:5].upper()
    ta, tb = Tenant(external_id=f"or-a-{uid}", name="A"), Tenant(external_id=f"or-b-{uid}", name="B")
    db.add_all([ta, tb])
    db.flush()
    o1, o2, o3, c = f"ZO1{uid}", f"ZO2{uid}", f"ZO3{uid}", f"ZC{uid}"
    db.add(Company(ticker=c, name=f"{c} Inc", exchange="NYSE", currency="USD",
                   company_type="research_candidate", valuation_model="unassigned"))
    db.add_all([
        WatchItem(symbol=f" {o1.lower()} ", company="Orfana Uno", tenant_id=ta.id),
        WatchItem(symbol=o2, company=None, tenant_id=ta.id),
        WatchItem(symbol=c, company=c, tenant_id=ta.id),
        WatchItem(symbol=o3, company="De B", tenant_id=tb.id),
        # simbolo en minusculas de una empresa que SI tiene ficha: no es huerfano (no se etiqueta "sin ficha")
        WatchItem(symbol=c.lower(), company="x", tenant_id=ta.id),
    ])
    for t in (o1, o2, o3, c):
        db.add(EarningsDate(ticker=t, event_date=date(2026, 11, 5), session="after_market", confirmed=True,
                            source="nasdaq+yahoo", source_label="NASDAQ+Yahoo", fetched_at=datetime(2026, 10, 19, 6, tzinfo=UTC)))
    db.commit()
    return ta, tb, o1, o2, o3, c


def test_calendar_includes_watchlist_symbols_without_company_and_warns():
    from app.services.earnings_dates_service import watch_symbols_without_company

    init_db()
    db = SessionLocal()
    try:
        ta, tb, o1, o2, o3, c = _orphan_setup(db)
        db.info["tenant_id"] = ta.id
        now = datetime(2026, 10, 19, 12, tzinfo=UTC)
        out = followed_calendar(db, date(2026, 10, 19), date(2026, 11, 30), now=now)
        events = {e["ticker"]: e for d in out["days"] for e in d["events"]}
        assert set(events) == {o1, o2, c}
        assert events[o2]["company"] == o2 and events[o2]["company_missing"] is True  # sin etiqueta: el simbolo, nunca un nombre inventado
        assert events[o1]["company_missing"] is True and events[o1]["company"] == "Orfana Uno"
        assert events[o1]["exchange"] is None and events[o1]["origin"] == "watchlist"
        assert events[c]["company_missing"] is False and events[c]["exchange"] == "NYSE"
        assert out["without_company"] == sorted([o1, o2])
        assert out["without_date_in_range"] == []
        assert watch_symbols_without_company(db) == {o1: "Orfana Uno", o2: None}
        assert out["followed_count"] == 3
        # sin etiqueta del usuario, el simbolo hace de nombre; nunca un nombre inventado
        wl = followed_calendar(db, date(2026, 10, 19), date(2026, 11, 30), now=now, scope="watchlist")
        assert wl["without_company"] == sorted([o1, o2]) and wl["followed_count"] == 3
    finally:
        db.rollback()
        db.close()


def test_calendar_without_company_is_isolated_between_tenants_and_creates_no_stub():
    from app.services.earnings_dates_service import watch_symbols_without_company

    init_db()
    db = SessionLocal()
    try:
        ta, tb, o1, o2, o3, c = _orphan_setup(db)
        now = datetime(2026, 10, 19, 12, tzinfo=UTC)
        db.info["tenant_id"] = tb.id
        # Capa explicita: sin el listener ORM que ya filtra por tenant, tenant_filters debe bastar por si sola.
        from sqlalchemy import event
        from sqlalchemy.orm import Session

        from app.core.database import _scope_tenant_queries

        event.remove(Session, "do_orm_execute", _scope_tenant_queries)
        try:
            out = followed_calendar(db, date(2026, 10, 19), date(2026, 11, 30), now=now)
            listed = watch_symbols_without_company(db)
        finally:
            event.listen(Session, "do_orm_execute", _scope_tenant_queries)
        events = {e["ticker"] for d in out["days"] for e in d["events"]}
        assert listed == {o3: "De B"}
        assert events == {o3} and out["without_company"] == [o3] and out["followed_count"] == 1
        assert o1 not in out["without_company"] and o2 not in out["without_company"]
        # lectura pura: ningun Company nuevo para los huerfanos
        assert db.scalar(select(Company).where(Company.ticker.in_([o1, o2, o3]))) is None
    finally:
        db.rollback()
        db.close()


def test_followed_route_skips_company_catalogue_for_empty_scoped_watchlist():
    from sqlalchemy import event

    from app.api.routes.calendar import followed_earnings_calendar
    from app.core.database import engine
    from app.models import Tenant

    init_db()
    with SessionLocal() as db:
        _, other, _, _, _, _ = _orphan_setup(db)
        empty = Tenant(external_id=f"calendar-empty-{other.id}", name="Empty")
        db.add(empty)
        db.commit()
        db.info["tenant_id"] = empty.id
        statements = []

        def capture(_conn, _cursor, statement, _params, _context, _executemany):
            statements.append(" ".join(statement.lower().split()))

        event.listen(engine, "before_cursor_execute", capture)
        try:
            result = followed_earnings_calendar(TODAY, TODAY, db)
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        assert result == {
            "desde": TODAY.isoformat(),
            "hasta": TODAY.isoformat(),
            "followed_count": 0,
            "count": 0,
            "days": [],
            "without_company": [],
            "without_date_in_range": [],
            "stale_date_in_range": [],
        }
        assert not any(
            sql.startswith("select companies.ticker from companies where") for sql in statements
        ), statements
