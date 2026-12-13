import logging

import pytest
from sqlalchemy import create_engine, text

from app.core import pool_probe
from app.core.config import Settings


def test_empty_model_overrides_env_is_an_empty_dict(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_OVERRIDES", "")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///test.db")
    assert Settings().llm_model_overrides == {}


def test_json_model_overrides_env_still_parses(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_OVERRIDES", '{"a": "b"}')
    monkeypatch.setenv("DATABASE_URL", "sqlite:///test.db")
    assert Settings().llm_model_overrides == {"a": "b"}


def test_pool_probe_reports_outstanding_connections(monkeypatch, caplog, tmp_path):
    monkeypatch.setattr(pool_probe, "_INSTALLED", False)
    monkeypatch.setattr(pool_probe, "_OUT", {})
    monkeypatch.setattr(pool_probe, "_LAST_DUMP", 0.0)
    engine = create_engine(f"sqlite:///{tmp_path}/p.db", connect_args={"check_same_thread": False})
    pool_probe.install(engine, threshold=2, min_interval_s=0)
    held = [engine.connect(), engine.connect()]
    with caplog.at_level(logging.WARNING, logger=pool_probe.logger.name):
        held.append(engine.connect())
    assert any("db pool pressure" in r.getMessage() for r in caplog.records)
    message = " ".join(r.getMessage() for r in caplog.records)
    assert "SELECT" not in message
    assert len(pool_probe.outstanding()) == 3
    for conn in held:
        conn.execute(text("select 1"))
        conn.close()
    assert pool_probe.outstanding() == []


def test_pool_probe_forgets_invalidated_and_closed_connections(monkeypatch, tmp_path):
    monkeypatch.setattr(pool_probe, "_INSTALLED", False)
    monkeypatch.setattr(pool_probe, "_OUT", {})
    engine = create_engine(f"sqlite:///{tmp_path / 'p.db'}")
    pool_probe.install(engine, threshold=99)
    a = engine.connect()
    b = engine.connect()
    assert len(pool_probe.outstanding()) == 2
    a.invalidate()
    a.close()
    b.close()
    assert pool_probe.outstanding() == []


def test_slow_request_middleware_logs_only_slow_requests(caplog):
    import asyncio

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def run(threshold):
        mw = pool_probe.SlowRequestMiddleware(app, threshold_s=threshold, pool_out=lambda: 7)
        scope = {"type": "http", "method": "GET", "path": "/x", "query_string": b"token=secret"}
        await mw(scope, None, lambda m: asyncio.sleep(0))

    with caplog.at_level(logging.WARNING, logger=pool_probe.logger.name):
        asyncio.run(run(60))
        assert "slow request" not in caplog.text
        asyncio.run(run(0))
    assert "slow request: GET /x status=200" in caplog.text
    assert "pool_checkedout=7" in caplog.text
    assert "secret" not in caplog.text


def test_pool_configuration_defaults():
    """VAL-PERF-007: connection pool configured with 10-20 connections."""
    settings = Settings(database_url="postgresql://user:pass@localhost/db")
    assert settings.db_pool_size == 10
    assert settings.db_max_overflow == 10
    assert settings.db_pool_timeout == 30.0
    assert settings.db_pool_recycle == 3600
    # Total connections: pool_size + max_overflow = 10 + 10 = 20


def test_pool_kwargs_applied_only_for_postgres():
    """Pool parameters are only applied to PostgreSQL, not SQLite."""
    from app.core.database import _engine_pool_kwargs

    settings = Settings(database_url="sqlite:///test.db")
    
    # SQLite should get empty dict (no pool params)
    sqlite_kwargs = _engine_pool_kwargs("sqlite:///test.db", settings)
    assert sqlite_kwargs == {}
    
    # PostgreSQL should get pool params
    pg_kwargs = _engine_pool_kwargs("postgresql://user:pass@localhost/db", settings)
    assert pg_kwargs["pool_size"] == 10
    assert pg_kwargs["max_overflow"] == 10
    assert pg_kwargs["pool_timeout"] == 30.0
    assert pg_kwargs["pool_recycle"] == 3600
    
    # PostgreSQL with driver suffix
    pg_psycopg_kwargs = _engine_pool_kwargs("postgresql+psycopg://user:pass@localhost/db", settings)
    assert pg_psycopg_kwargs["pool_size"] == 10


def test_pool_pre_ping_enabled():
    """Pool pre-ping is enabled to detect stale connections."""
    from app.core.database import engine
    
    # Check that pool_pre_ping is set on the engine
    assert engine.pool._pre_ping is True


def test_query_summary_logs_names_and_only_allowlisted_values():
    summary = pool_probe.query_summary(
        b"lane=macro&limit=100&offset=20&ticker=aapl&tickers=AAPL,MSFT,,NVDA&token=secret&q=mi+busqueda"
    )
    assert summary == "lane=macro,limit=100,offset=20,ticker,tickers=n3,token,q"
    assert "secret" not in summary and "busqueda" not in summary


def test_query_summary_edges():
    assert pool_probe.query_summary(None) == "-"
    assert pool_probe.query_summary(b"") == "-"
    assert pool_probe.query_summary("limit=5") == "limit=5"
    # valor permitido pero con forma sospechosa: solo el nombre
    assert pool_probe.query_summary(b"lane=macro%20x%3Bdrop") == "lane=?"
    assert pool_probe.query_summary(b"ticker=a%2Fb") == "ticker"
    # nombre raro: nunca se vuelca tal cual
    assert pool_probe.query_summary(b"secret%20key=1") == "?"
    assert len(pool_probe.query_summary(("&".join(f"p{i}=1" for i in range(500))).encode())) <= 200


def test_query_summary_never_raises(monkeypatch):
    monkeypatch.setattr(pool_probe, "parse_qsl", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert pool_probe.query_summary(b"a=1") == "?"


def test_slow_request_log_carries_query_summary_without_secrets(caplog):
    import asyncio

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def run():
        mw = pool_probe.SlowRequestMiddleware(app, threshold_s=0, pool_out=lambda: 1)
        scope = {"type": "http", "method": "GET", "path": "/api/news", "query_string": b"lane=macro&limit=100&token=secret"}
        await mw(scope, None, lambda m: asyncio.sleep(0))

    with caplog.at_level(logging.WARNING, logger=pool_probe.logger.name):
        asyncio.run(run())
    assert "query=lane=macro,limit=100,token" in caplog.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize("field", ["lane", "sort", "scope", "press", "limit", "offset"])
@pytest.mark.parametrize("secret", ["TOKEN-DEMO-123456", "abc123secret", "sk_live_9", "123456", "A-B-C-D"])
def test_query_summary_never_echoes_unlisted_value_under_any_field(field, secret):
    summary = pool_probe.query_summary(f"{field}={secret}".encode())
    assert secret not in summary and secret.upper() not in summary
    assert summary == f"{field}=?"


def test_query_summary_closed_catalogs_pass_real_values():
    for lane in ("empresa", "macro", "gobierno"):
        assert pool_probe.query_summary(f"lane={lane}".encode()) == f"lane={lane}"
    for scope in ("tenant", "shared", "letters", "library", "followed", "all", "watchlist", "portfolio", "company"):
        assert pool_probe.query_summary(f"scope={scope}".encode()) == f"scope={scope}"
    for sort in ("trades", "late", "recent", "on_time"):
        assert pool_probe.query_summary(f"sort={sort}".encode()) == f"sort={sort}"
    for press in ("true", "false", "0", "1"):
        assert pool_probe.query_summary(f"press={press}".encode()) == f"press={press}"
    assert pool_probe.query_summary(b"limit=100&offset=20") == "limit=100,offset=20"
    assert pool_probe.query_summary(b"limit=99999") == "limit=99999"
    assert pool_probe.query_summary(b"limit=100000") == "limit=?"


@pytest.mark.parametrize("secret", ["SECRET", "TOKEN1", "AWSKEY", "A1B2C3", "ABCDEF", "aapl", "BRK-B", "0700.HK"])
def test_ticker_value_is_never_emitted(secret):
    summary = pool_probe.query_summary(f"ticker={secret}".encode())
    assert summary == "ticker"
    assert secret.lower() not in summary.lower()


def test_catalogs_cover_real_route_values():
    """Contrasta los catalogos con las rutas reales (no con una lista copiada)."""
    import re
    from pathlib import Path

    from app.api.routes import memory

    routes = Path(pool_probe.__file__).resolve().parents[1] / "api" / "routes"
    scopes = set(memory._MEMORY_SCOPES)
    for name in ("bottlenecks", "knowledge", "thesis_track_record"):
        for lit in re.findall(r"scope: Literal\[([^\]]+)\]", (routes / f"{name}.py").read_text()):
            scopes |= set(re.findall(r'"(\w+)"', lit))
    for name in ("sources", "calendar"):
        for pat in re.findall(r'scope: Annotated\[str \| None, Query\(pattern="\^\(([^)]+)\)\$"', (routes / f"{name}.py").read_text()):
            scopes |= set(pat.split("|"))
    assert {"portfolio", "company", "followed", "all", "tenant", "shared", "letters", "library"} <= scopes
    assert scopes <= pool_probe._QUERY_CATALOG["scope"]
    pol = re.search(r'sort: str = Query\(default="trades", pattern="\^\(([^)]+)\)\$"', (routes / "politicians.py").read_text())
    assert set(pol.group(1).split("|")) <= pool_probe._QUERY_CATALOG["sort"]
    news = re.search(r"lane: Literal\[([^\]]+)\]", (routes / "news.py").read_text())
    assert set(re.findall(r'"(\w+)"', news.group(1))) <= pool_probe._QUERY_CATALOG["lane"]


def test_latency_summary_aggregates_by_route_template(caplog):
    import asyncio
    from types import SimpleNamespace

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})

    async def run():
        mw = pool_probe.SlowRequestMiddleware(
            app, threshold_s=60, pool_out=lambda: 1,
            summary_interval_s=0, summary_every=3,
        )
        for ticker in ("AAPL", "MSFT"):
            scope = {
                "type": "http", "method": "GET",
                "path": f"/api/watchlist/dca-signals/{ticker}/backtest",
                "query_string": b"",
                "route": SimpleNamespace(
                    path="/api/watchlist/dca-signals/{symbol}/backtest"
                ),
            }
            await mw(scope, None, lambda m: asyncio.sleep(0))
        scope = {
            "type": "http", "method": "GET", "path": "/api/propicks/gems",
            "query_string": b"",
            "route": SimpleNamespace(path="/api/propicks/gems"),
        }
        await mw(scope, None, lambda m: asyncio.sleep(0))

    with caplog.at_level(logging.WARNING, logger=pool_probe.logger.name):
        asyncio.run(run())
    assert "latency summary" in caplog.text
    assert "GET /api/watchlist/dca-signals/{symbol}/backtest n=2" in caplog.text
    assert "GET /api/propicks/gems n=1" in caplog.text
    # La plantilla nunca lleva el ticker concreto.
    assert "AAPL" not in caplog.text and "MSFT" not in caplog.text


def test_latency_summary_unmatched_route_and_no_summary_before_due(caplog):
    import asyncio

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 404, "headers": []})

    async def run():
        mw = pool_probe.SlowRequestMiddleware(
            app, threshold_s=60, pool_out=lambda: 1,
            summary_interval_s=0, summary_every=2,
        )
        scope = {"type": "http", "method": "GET", "path": "/nope", "query_string": b""}
        await mw(scope, None, lambda m: asyncio.sleep(0))
        assert "latency summary" not in caplog.text
        await mw(scope, None, lambda m: asyncio.sleep(0))

    with caplog.at_level(logging.WARNING, logger=pool_probe.logger.name):
        asyncio.run(run())
    assert "GET unmatched n=2" in caplog.text


def test_latency_summary_includes_bounded_p95(caplog):
    """Media sana + cola mala: el p95 del resumen lo hace visible."""
    from types import SimpleNamespace

    async def app(scope, receive, send):  # pragma: no cover - no se llama
        raise AssertionError

    mw = pool_probe.SlowRequestMiddleware(
        app, threshold_s=5.0, pool_out=lambda: 0,
        summary_interval_s=0, summary_every=20,
    )
    scope = {"method": "GET", "route": SimpleNamespace(path="/api/propicks/gems")}
    with caplog.at_level(logging.WARNING, logger=pool_probe.logger.name):
        for _ in range(18):
            mw._record(scope, 0.05)   # 50 ms
        mw._record(scope, 4.0)        # cola: 4 s, bajo el umbral de lenta
        mw._record(scope, 4.0)
    message = " ".join(r.getMessage() for r in caplog.records)
    assert "latency summary" in message
    assert "GET /api/propicks/gems n=20" in message
    # nearest-rank: ceil(0.95*20)=19 -> la muestra 19 de 20 ordenadas = 4 s.
    assert "p95_ms=4000" in message
    assert "max_ms=4000" in message
    assert "slow=0" in message


def test_latency_samples_are_bounded_per_route():
    async def app(scope, receive, send):  # pragma: no cover - no se llama
        raise AssertionError

    mw = pool_probe.SlowRequestMiddleware(
        app, threshold_s=5.0, pool_out=lambda: 0,
        summary_interval_s=0, summary_every=0,
    )
    scope = {"method": "GET", "route": None}
    for i in range(mw.SAMPLES_PER_ROUTE + 50):
        mw._record(scope, i / 1000)
    row = mw._stats["GET unmatched"]
    assert row[0] == mw.SAMPLES_PER_ROUTE + 50
    assert len(row[4]) == mw.SAMPLES_PER_ROUTE
    assert pool_probe.SlowRequestMiddleware._p95_ms([]) == "-"
