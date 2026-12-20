"""Focused regression tests for PR 3 (perf/backend-hotpaths-and-bff)."""

from __future__ import annotations

import asyncio
import json
import time
from collections import OrderedDict
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.core.database as db_module
from app.core.auth import ResearchPrincipal, sign_research_identity
from app.core.config import Settings
from app.core.database import Base, invalidate_tenant_cache
from app.core.rate_limit import AuthFailureLimitMiddleware
from app.llm.tenant_config import TenantLLMConfig
from app.models import (
    Company,
    DividendRecord,
    FXRate,
    MarketPrice,
    Portfolio,
    Position,
    Tenant,
    TenantLLMSettings,
    Transaction,
)
from app.services import byok_quote_service
from app.services.dividend_projection_service import DividendProjectionService
from app.services.portfolio_history_service import PortfolioHistoryService
from app.services.portfolio_wealth_service import PortfolioWealthService
from app.services.tenant_llm_settings_service import (
    TenantLLMUpdate,
    bind_tenant_llm_settings,
    invalidate_tenant_llm_settings_cache,
    save_tenant_settings,
)


def _sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _count_sql(engine):
    statements: list[str] = []

    def _listener(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        statements.append(statement)

    class _Ctx:
        def __enter__(self):
            event.listen(engine, "before_cursor_execute", _listener)
            return statements

        def __exit__(self, *_args):
            event.remove(engine, "before_cursor_execute", _listener)

    return _Ctx()


# ---------------------------------------------------------------------------
# 2. AuthFailureLimitMiddleware skips Redis ZCOUNT on valid HMAC traffic
# ---------------------------------------------------------------------------
def test_auth_failure_middleware_skips_count_hits_for_valid_hmac(monkeypatch):
    secret = "test-secret-key-for-hmac-32-chars!!"
    fake_settings = SimpleNamespace(
        rate_limit_enabled=True,
        is_local_environment=False,
        redis_url="redis://localhost:6379/0",
        research_auth_secret=secret,
        research_auth_max_age_seconds=300,
        forwarded_allow_ips="",
    )
    monkeypatch.setattr("app.core.rate_limit.get_settings", lambda: fake_settings)

    count_calls = []

    async def fake_count(*_args, **_kwargs):
        count_calls.append(1)
        return 999  # would 429 if consulted!

    monkeypatch.setattr("app.core.rate_limit._count_hits", fake_count)

    async def ok_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = AuthFailureLimitMiddleware(ok_app, limit=5)

    ts = str(int(time.time()))
    sig = sign_research_identity(secret, tenant_id="t1", user_id="u1", timestamp=ts)
    valid_scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/portfolio/summary",
        "client": ("203.0.113.10", 12345),
        "headers": [
            (b"x-cavaai-tenant", b"t1"),
            (b"x-cavaai-user", b"u1"),
            (b"x-cavaai-timestamp", ts.encode()),
            (b"x-cavaai-signature", sig.encode()),
        ],
    }
    sent: list[dict] = []

    async def send(msg):
        sent.append(msg)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    asyncio.run(middleware(valid_scope, receive, send))
    assert sent[0]["status"] == 200
    assert count_calls == []

    # Invalid/unsigned traffic STILL checks _count_hits and gets 429.
    invalid_scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/portfolio/summary",
        "client": ("203.0.113.10", 12345),
        "headers": [(b"x-cavaai-tenant", b"t1")],
    }
    sent.clear()
    asyncio.run(middleware(invalid_scope, receive, send))
    assert sent[0]["status"] == 429
    assert len(count_calls) == 1


# ---------------------------------------------------------------------------
# 3. Short-TTL caches in get_db and bind_tenant_llm_settings
# ---------------------------------------------------------------------------
def test_get_db_cache_hit_zero_sql_and_invalidation(monkeypatch):
    engine1, factory1 = _sqlite_session_factory()
    engine2, factory2 = _sqlite_session_factory()
    invalidate_tenant_cache()

    monkeypatch.setattr(db_module, "SessionLocal", factory1)
    monkeypatch.setattr(db_module.settings, "research_auth_required", True)

    with factory1() as s:
        t1 = Tenant(external_id="ext-1", name="T1", status="active", metadata_={"language": "es"})
        t2 = Tenant(external_id="ext-2", name="T2", status="active", metadata_={"language": "en"})
        s.add_all([t1, t2])
        s.commit()
        t1_id, t2_id = t1.id, t2.id

    with factory2() as s:
        other = Tenant(external_id="ext-1", name="Other", status="active", metadata_={"language": "en"})
        s.add(other)
        s.commit()
        other_id = other.id

    principal1 = ResearchPrincipal(tenant_external_id="ext-1", user_id="u1")
    principal2 = ResearchPrincipal(tenant_external_id="ext-2", user_id="u2")

    def _run_get_db(principal):
        req = SimpleNamespace(method="GET", url=SimpleNamespace(path="/api/portfolio/summary"), state=SimpleNamespace())
        released = {"n": 0}
        lease = SimpleNamespace(release=lambda: released.__setitem__("n", released["n"] + 1))
        gen = db_module.get_db(principal=principal, request=req, _admission=lease)
        session = next(gen)
        info = dict(session.info)
        state_tid = req.state.tenant_id
        try:
            next(gen)
        except StopIteration:
            pass
        return info, state_tid, released["n"]

    # First call populates cache; second call executes 0 SQL statements.
    info1, state1, rel1 = _run_get_db(principal1)
    assert info1["tenant_id"] == t1_id
    assert state1 == t1_id
    assert rel1 == 1

    with _count_sql(engine1) as q:
        info1_warm, state1_warm, rel1_warm = _run_get_db(principal1)
    assert q == []
    assert info1_warm["tenant_id"] == t1_id
    assert state1_warm == t1_id
    assert rel1_warm == 1

    # Distinct tenant stays isolated.
    info2, _, _ = _run_get_db(principal2)
    assert info2["tenant_id"] == t2_id

    # Distinct engine with same external_id stays strictly isolated!
    monkeypatch.setattr(db_module, "SessionLocal", factory2)
    info_other, _, _ = _run_get_db(principal1)
    assert info_other["tenant_id"] == other_id
    monkeypatch.setattr(db_module, "SessionLocal", factory1)

    # Language update via ORM invalidates immediately on commit.
    with factory1() as s:
        row = s.get(Tenant, t1_id)
        row.metadata_ = {"language": "en"}
        s.commit()

    monkeypatch.setattr("app.core.i18n.language_enabled", lambda: True)
    info1_lang, _, _ = _run_get_db(principal1)
    assert info1_lang["language"] == "en"

    # Status update to suspended invalidates immediately -> 403.
    with factory1() as s:
        row = s.get(Tenant, t1_id)
        row.status = "suspended"
        s.commit()

    with pytest.raises(HTTPException) as exc:
        _run_get_db(principal1)
    assert exc.value.status_code == 403

    # Explicit invalidation (privacy delete path) also clears cached active entry.
    info2_before, _, _ = _run_get_db(principal2)
    assert info2_before["tenant_id"] == t2_id
    invalidate_tenant_cache(external_id="ext-2", tenant_id=t2_id)
    with _count_sql(engine1) as q_after:
        _run_get_db(principal2)
    assert len(q_after) >= 1


def test_bind_tenant_llm_settings_cache_and_invalidation(monkeypatch):
    engine, factory = _sqlite_session_factory()
    invalidate_tenant_llm_settings_cache()

    with factory() as s:
        t1 = Tenant(external_id="llm-1", name="LLM1", status="active")
        s.add(t1)
        s.commit()
        tid = t1.id

    async def _invoke(db: Session):
        from app.llm.tenant_config import current_tenant_llm_config

        gen = bind_tenant_llm_settings(db)
        await gen.__anext__()
        val = current_tenant_llm_config()
        try:
            await gen.__anext__()
        except StopAsyncIteration:
            pass
        return val

    # Cold miss caches None -> warm hit executes 0 SQL statements.
    with factory() as db:
        db.info["tenant_id"] = tid
        assert asyncio.run(_invoke(db)) is None
        with _count_sql(engine) as q:
            assert asyncio.run(_invoke(db)) is None
        assert q == []

    # Errors are NEVER cached.
    error_cfg = TenantLLMConfig(provider="custom", base_url="", model="", error="tenant_llm_settings_unavailable")
    invalidate_tenant_llm_settings_cache()
    calls = {"n": 0}

    def fake_load(_db, _tid):
        calls["n"] += 1
        return error_cfg

    monkeypatch.setattr("app.services.tenant_llm_settings_service._load_config_and_release", fake_load)
    with factory() as db:
        db.info["tenant_id"] = tid
        assert asyncio.run(_invoke(db)) == error_cfg
        assert asyncio.run(_invoke(db)) == error_cfg
    assert calls["n"] == 2

    # Saving settings invalidates cache immediately.
    invalidate_tenant_llm_settings_cache()
    monkeypatch.undo()
    settings = Settings(app_env="test", llm_settings_encryption_key="a" * 32)
    with factory() as db:
        db.info["tenant_id"] = tid
        save_tenant_settings(
            db,
            TenantLLMUpdate(provider="openai", model="gpt-4o-mini", api_key=None, enabled=True),
            settings=settings,
        )
        db.commit()
    with factory() as db:
        db.info["tenant_id"] = tid
        cfg = asyncio.run(_invoke(db))
        assert cfg is not None and cfg.model == "gpt-4o-mini"

    # ORM delete invalidates immediately.
    with factory() as db:
        db.info["tenant_id"] = tid
        row = db.query(TenantLLMSettings).filter_by(tenant_id=tid).one()
        db.delete(row)
        db.commit()
    with factory() as db:
        db.info["tenant_id"] = tid
        assert asyncio.run(_invoke(db)) is None


# ---------------------------------------------------------------------------
# 4. PortfolioHistoryService eliminates 2xN+1
# ---------------------------------------------------------------------------
def test_portfolio_history_o1_queries():
    def _measure(n_rows: int):
        engine, factory = _sqlite_session_factory()
        with factory() as db:
            tenant = Tenant(external_id=f"hist-{n_rows}", name="Hist", status="active")
            db.add(tenant)
            db.commit()
            db.info["tenant_id"] = tenant.id
            db.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
            companies = []
            for i in range(n_rows):
                c = Company(ticker=f"T{i:03d}", name=f"Co {i}", exchange="NASDAQ", currency="USD", company_type="operating", valuation_model="unassigned")
                db.add(c)
                companies.append(c)
            db.flush()
            base_day = date.today()
            for i, c in enumerate(companies):
                d = base_day - timedelta(days=i % 20)
                db.add(
                    Transaction(
                        company_id=c.id,
                        action="buy",
                        quantity=Decimal("1"),
                        price=Decimal("10"),
                        fees=Decimal("0"),
                        currency="USD",
                        trade_date=d,
                    )
                )
            for delta in range(21):
                db.add(
                    FXRate(
                        base_currency="EUR",
                        quote_currency="USD",
                        rate_date=base_day - timedelta(days=delta),
                        rate=Decimal("1.10"),
                        source="test",
                    )
                )
            db.commit()

            with _count_sql(engine) as q:
                out = PortfolioHistoryService().history(db, kind="buy", limit=50, offset=0)
            return out, len(q)

    small_out, small_q = _measure(4)
    large_out, large_q = _measure(50)
    assert len(small_out["items"]) == 4
    assert len(large_out["items"]) == 50
    assert all(item["fx_rate"] == pytest.approx(1.10) for item in large_out["items"])
    assert small_q == large_q
    assert large_q <= 6


# ---------------------------------------------------------------------------
# 5. Bounded MarketPrice / DividendRecord scans + cached dividend projection
# ---------------------------------------------------------------------------
def test_wealth_and_dividend_projection_bounded_queries():
    engine, factory = _sqlite_session_factory()
    with factory() as db:
        tenant = Tenant(external_id="wealth-1", name="W", status="active")
        db.add(tenant)
        db.commit()
        db.info["tenant_id"] = tenant.id
        p = Portfolio(name="Main", base_currency="EUR", is_default=True)
        c = Company(ticker="AAPL", name="Apple", exchange="NASDAQ", currency="EUR", domicile_country="US", company_type="operating", valuation_model="unassigned")
        db.add_all([p, c])
        db.flush()
        db.add(
            Position(
                portfolio_id=p.id,
                company_id=c.id,
                quantity=Decimal("10"),
                average_cost=Decimal("100"),
                market_price=Decimal("120"),
                currency="EUR",
                base_currency="EUR",
                as_of=date.today(),
            )
        )
        for i in range(45):
            db.add(
                MarketPrice(
                    company_id=c.id,
                    date=date.today() - timedelta(days=i),
                    close=Decimal("120"),
                    volume=1000 + i,
                    quote_currency="EUR",
                )
            )
        db.add(
            Transaction(
                company_id=c.id,
                action="buy",
                quantity=Decimal("10"),
                price=Decimal("100"),
                fees=Decimal("0"),
                currency="EUR",
                trade_date=date.today() - timedelta(days=10),
            )
        )
        # Old dividend outside window must not be scanned into projection/_decisions.
        db.add(DividendRecord(company_id=c.id, ex_date=date.today() - timedelta(days=400), amount=Decimal("1"), currency="EUR", source="fmp"))
        db.add(DividendRecord(company_id=c.id, ex_date=date.today() - timedelta(days=5), amount=Decimal("2"), currency="EUR", source="fmp"))
        db.commit()

        svc = PortfolioWealthService()
        with _count_sql(engine) as q_liq:
            liq = svc._liquidity(db, [{"company_id": c.id}])
        assert "ROW_NUMBER()" in q_liq[0].upper()
        # Average of latest 30 volumes: 1000..1029 -> 1014.5
        assert liq[c.id] == Decimal("1014.5")

        with _count_sql(engine) as q_dec:
            dec = svc._decisions(db, date.today())
        assert any("ROW_NUMBER()" in s.upper() for s in q_dec)
        assert dec["items"][0]["dividends_since_trade"] == 20.0

        with _count_sql(engine) as q_div:
            proj = DividendProjectionService().project(db, months=12)
        assert any("dividend_records" in s.lower() and "ex_date >=" in s.lower() for s in q_div)
        assert proj["months"]

    # Confirm _project_cached uses @cached under PORTFOLIO_VALUATION_PREFIX.
    assert hasattr(DividendProjectionService._project_cached, "__wrapped__")


# ---------------------------------------------------------------------------
# 6. portfolio_xray_service & risk route reuse cached_portfolio_valuation
# ---------------------------------------------------------------------------
def test_xray_and_risk_route_use_cached_dashboard(monkeypatch):
    from app.api.routes import risk as risk_route
    from app.services import portfolio_xray_service

    sentinel = {"equity_value": 100.0, "cash_assets_base": 10.0, "base_currency": "EUR", "positions": [], "sector_exposure": {}}
    called = []

    def fake_cached(db):
        called.append(db)
        return sentinel

    monkeypatch.setattr(portfolio_xray_service, "risk_dashboard", fake_cached)
    monkeypatch.setattr(portfolio_xray_service, "portfolio_xray_enabled", lambda: True)
    monkeypatch.setattr(risk_route, "cached_risk_dashboard", fake_cached)

    dummy_db = object()
    assert risk_route.risk_dashboard(dummy_db) is sentinel
    portfolio_xray_service.build_portfolio_xray(dummy_db)
    assert len(called) == 2


# ---------------------------------------------------------------------------
# 7. market quotes batch uses mget + L1 backfill + pipeline + LRU
# ---------------------------------------------------------------------------
def test_market_quotes_batch_mget_backfill_pipeline_and_lru(monkeypatch):
    from app.api.routes import market

    redis_store: dict[str, str] = {}
    calls = {"mget": 0, "pipe_exec": 0, "yahoo": 0}

    class FakePipe:
        def __init__(self):
            self.ops = []

        def set(self, k, v, ex=None):
            self.ops.append((k, v, ex))

        def execute(self):
            calls["pipe_exec"] += 1
            for k, v, _ex in self.ops:
                redis_store[k] = v

    class FakeRedis:
        def mget(self, keys):
            calls["mget"] += 1
            return [redis_store.get(k) for k in keys]

        def pipeline(self):
            return FakePipe()

    fake_redis = FakeRedis()
    monkeypatch.setattr(market, "_batch_redis_client", lambda: fake_redis)
    monkeypatch.setattr(
        market,
        "_fetch_yahoo_quote",
        lambda _client, sym: (calls.__setitem__("yahoo", calls["yahoo"] + 1) or {"symbol": sym, "price": 100.0}),
    )

    with market._quote_cache_lock:
        market._quote_cache = OrderedDict()

    # Pre-seed AAPL in L2 Redis only.
    redis_store[market._quote_redis_key("AAPL")] = json.dumps({"symbol": "AAPL", "price": 150.0})

    # Call 1: AAPL hits L2 (single mget), MSFT + NVDA miss -> 1 pipeline write.
    out = market.market_quotes_batch(market.MarketQuotesBatchIn(symbols=["AAPL", "MSFT", "NVDA"]))
    assert out["quotes"]["AAPL"]["price"] == 150.0
    assert out["quotes"]["MSFT"]["price"] == 100.0
    assert calls["mget"] == 1
    assert calls["pipe_exec"] == 1
    assert calls["yahoo"] == 2

    # Call 2: All 3 now sit in L1 (backfilled from L2 + fetch) -> 0 Redis calls!
    out2 = market.market_quotes_batch(market.MarketQuotesBatchIn(symbols=["AAPL", "MSFT", "NVDA"]))
    assert out2["quotes"]["AAPL"]["price"] == 150.0
    assert calls["mget"] == 1
    assert calls["pipe_exec"] == 1

    # Verify LRU eviction removes oldest entry instead of clearing everything.
    monkeypatch.setattr(market, "_QUOTE_CACHE_MAX", 3)
    market.market_quotes_batch(market.MarketQuotesBatchIn(symbols=["GOOG"]))
    with market._quote_cache_lock:
        assert len(market._quote_cache) == 3
        assert "AAPL" not in market._quote_cache
        assert "GOOG" in market._quote_cache


# ---------------------------------------------------------------------------
# 8. BYOK shared AsyncClient + threadpool offloading
# ---------------------------------------------------------------------------
def test_byok_shared_client_and_threadpool(monkeypatch):
    seen_threads: list[int] = []
    import threading

    def fake_resolve(_db, _tid, provider):
        seen_threads.append(threading.get_ident())
        return ("key-1", "ns") if provider == "twelvedata" else (None, "ns")

    monkeypatch.setattr(byok_quote_service, "resolve_provider_key", fake_resolve)
    byok_quote_service._private_cache.clear()

    main_tid = threading.get_ident()
    handler = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={"close": "185.5", "timestamp": int(time.time()), "currency": "USD"},
        )
    )

    async def _run():
        q = await byok_quote_service.fetch_byok_quote(
            MagicMock(), 1, "AAPL", transport=handler,
        )
        c1 = byok_quote_service._shared_byok_client()
        c2 = byok_quote_service._shared_byok_client()
        assert c1 is c2
        await byok_quote_service.aclose_shared_byok_client()
        assert c1.is_closed
        return q

    quote = asyncio.run(_run())
    assert quote is not None and quote.price == 185.5
    assert seen_threads and all(t != main_tid for t in seen_threads)


# ---------------------------------------------------------------------------
# 9. /api/portfolio/positions uses tuple IN and static empty fiscal dict
# ---------------------------------------------------------------------------
def test_portfolio_positions_tuple_in_and_no_per_row_fiscal_fallback(monkeypatch):
    from app.api.routes import portfolio as portfolio_route

    engine, factory = _sqlite_session_factory()
    with factory() as db:
        tenant = Tenant(external_id="pos-1", name="Pos", status="active")
        db.add(tenant)
        db.commit()
        db.info["tenant_id"] = tenant.id
        p = Portfolio(name="Main", base_currency="EUR", is_default=True)
        c1 = Company(ticker="AAA", name="AAA", exchange="BME", currency="EUR", company_type="operating", valuation_model="unassigned")
        c2 = Company(ticker="BBB", name="BBB", exchange="BME", currency="EUR", company_type="operating", valuation_model="unassigned")
        db.add_all([p, c1, c2])
        db.flush()
        d1 = date.today() - timedelta(days=1)
        d2 = date.today() - timedelta(days=2)
        db.add_all([
            Position(portfolio_id=p.id, company_id=c1.id, quantity=Decimal("1"), average_cost=Decimal("10"), market_price=Decimal("12"), currency="EUR", base_currency="EUR", as_of=d1),
            Position(portfolio_id=p.id, company_id=c2.id, quantity=Decimal("2"), average_cost=Decimal("20"), market_price=Decimal("22"), currency="EUR", base_currency="EUR", as_of=d2),
            MarketPrice(company_id=c1.id, date=d1, close=Decimal("12"), source="yahoo"),
            MarketPrice(company_id=c2.id, date=d2, close=Decimal("22"), source="yahoo"),
        ])
        db.commit()

        monkeypatch.setattr(portfolio_route, "_fiscal_info_batch", lambda *_a, **_kw: {})
        fallback_calls = []
        monkeypatch.setattr(portfolio_route, "_fiscal_info", lambda *_a, **_kw: fallback_calls.append(1) or {})

        with _count_sql(engine) as q:
            res = portfolio_route.positions(page=1, page_size=50, limit=None, offset=None, db=db)

        assert res["page_info"]["total_items"] == 2
        assert fallback_calls == []
        assert any("(market_prices.company_id, market_prices.date) IN" in s for s in q)
        assert all(item["first_buy_date"] is None for item in res["items"])
