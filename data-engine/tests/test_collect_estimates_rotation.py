"""EV-5012: el barrido de estimaciones empieza por las empresas con la recogida mas antigua."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, ConnectorState, Tenant
from app.services import analyst_press_estimates as mod
from app.services.analyst_press_estimates import (
    COLLECTOR_NAME,
    failure_backoff,
    order_by_oldest_refresh,
    record_collect_failure,
)
from app.workers import dramatiq_app as worker

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine, expire_on_commit=False)() as session:
        t1, t2 = Tenant(external_id="a", name="A"), Tenant(external_id="b", name="B")
        session.add_all([t1, t2])
        session.flush()
        companies = [Company(ticker=t, name=t, exchange="NASDAQ", currency="USD", company_type="holding",
                             valuation_model="unassigned") for t in ("AAA", "BBB", "CCC", "DDD")]
        session.add_all(companies)
        session.flush()
        yield session, t1, t2, companies
    engine.dispose()


def _state(session, tenant, company, ts, connector=COLLECTOR_NAME, feed_url=None):
    session.add(ConnectorState(tenant_id=tenant.id, connector=connector, company_id=company.id,
                               feed_url=feed_url, last_success_at=ts, metadata_={}))
    session.flush()


def test_nunca_recogidas_primero_luego_mas_antiguas_y_desempate_por_ticker(db):
    s, t1, _, (a, b, c, d) = db
    _state(s, t1, a, NOW - timedelta(hours=1))
    _state(s, t1, b, NOW - timedelta(days=5))
    # c y d sin marca: primero, por ticker
    out = order_by_oldest_refresh(s, t1.id, [a, b, d, c])
    assert [x.ticker for x in out] == ["CCC", "DDD", "BBB", "AAA"]


def test_ignora_otro_tenant_otro_conector_y_feed(db):
    s, t1, t2, (a, b, c, d) = db
    _state(s, t2, a, NOW - timedelta(days=9))           # otro tenant: no cuenta para t1
    _state(s, t1, b, NOW - timedelta(days=9), connector="otro")
    _state(s, t1, c, NOW, feed_url="https://f.example")   # marca por feed: no cuenta
    _state(s, t1, d, NOW - timedelta(days=3))
    out = order_by_oldest_refresh(s, t1.id, [d, c, b, a])
    assert [x.ticker for x in out] == ["AAA", "BBB", "CCC", "DDD"]


def test_actor_corta_a_mitad_y_procesa_la_mas_antigua(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(worker, "_session", lambda *a: db)
    watch = SimpleNamespace(symbol="x")
    companies = [SimpleNamespace(id=i, ticker=t) for i, t in ((1, "NEW"), (2, "OLD"), (3, "MID"))]
    first, second = MagicMock(), MagicMock()
    first.all.return_value, second.all.return_value = [watch], companies
    db.scalars.side_effect = [first, second]
    tenants = []
    monkeypatch.setattr(mod, "order_by_oldest_refresh",
                        lambda _db, tenant, cs: tenants.append(tenant) or sorted(cs, key=lambda c: {"OLD": 0, "MID": 1, "NEW": 2}[c.ticker]))

    class OneThenExpired:
        def __init__(self, seconds):
            self.truncated = False
            self.calls = 0

        def expired(self):
            self.calls += 1
            if self.calls > 1:
                self.truncated = True
            return self.truncated

    monkeypatch.setattr("app.services.ticker_news_lane.Deadline", OneThenExpired)
    done = []
    monkeypatch.setattr("app.services.analyst_press_estimates.refresh_press_estimates",
                        lambda _db, c, tenant, **kw: done.append(c.ticker) or {"stored": [1]})
    monkeypatch.setattr("app.services.guidance_backfill.ensure_backfill", lambda *a, **k: None)
    monkeypatch.setattr("app.services.estimate_accuracy.freeze_consensus", lambda *a, **k: None)
    monkeypatch.setattr("app.services.own_consensus.build_company_consensus", lambda *a, **k: {})

    out = worker.collect_analyst_estimates.fn(tenant_id=7, user_id="u")

    assert tenants == [7]  # el actor pasa su propio tenant al orden
    assert done == ["OLD"]
    assert out == {"actor": "collect_analyst_estimates", "status": "partial", "stored": {"OLD": 1},
                   "truncated": True, "skipped_companies": 2}


def _naive(ts):
    return ts.replace(tzinfo=None)


def _fail_state(session, tenant, company, errors, failed_at, success=None):
    session.add(ConnectorState(tenant_id=tenant.id, connector=COLLECTOR_NAME, company_id=company.id,
                               feed_url=None, last_success_at=success, consecutive_errors=errors,
                               metadata_={"last_failure_at": failed_at.isoformat()} if failed_at else {}))
    session.flush()


def test_failure_backoff_exacto():
    assert failure_backoff(0) == timedelta(0)
    assert failure_backoff(-1) == timedelta(0)
    assert failure_backoff(1) == timedelta(days=1)
    assert failure_backoff(2) == timedelta(days=2)
    assert failure_backoff(3) == timedelta(days=4)
    assert failure_backoff(4) == timedelta(days=7)
    assert failure_backoff(30) == timedelta(days=7)


def test_la_que_falla_siempre_no_queda_primera(db):
    s, t1, _, (a, b, c, d) = db
    _fail_state(s, t1, a, 3, NOW - timedelta(hours=1))      # en backoff hasta NOW+3d23h
    _fail_state(s, t1, b, 1, NOW - timedelta(days=2))        # backoff vencido (1 d): vuelve a su sitio
    _state(s, t1, c, NOW - timedelta(days=1))
    out = order_by_oldest_refresh(s, t1.id, [a, b, c, d], now=NOW)
    # d nunca recogida, b sin success (fallo vencido) -> primero por ticker; c con success; a al final
    assert [x.ticker for x in out] == ["BBB", "DDD", "CCC", "AAA"]


def test_en_backoff_se_ordenan_por_fin_de_backoff(db):
    s, t1, _, (a, b, *_rest) = db
    _fail_state(s, t1, a, 2, NOW - timedelta(hours=1))       # hasta NOW+1d23h
    _fail_state(s, t1, b, 1, NOW - timedelta(hours=1))       # hasta NOW+23h
    assert [x.ticker for x in order_by_oldest_refresh(s, t1.id, [a, b], now=NOW)] == ["BBB", "AAA"]


def test_backoff_justo_en_el_limite_ya_no_aplica(db):
    s, t1, _, (a, b, *_rest) = db
    _fail_state(s, t1, a, 1, NOW - timedelta(days=1))        # until == now: no es > now
    _state(s, t1, b, NOW - timedelta(days=1))
    assert [x.ticker for x in order_by_oldest_refresh(s, t1.id, [b, a], now=NOW)] == ["AAA", "BBB"]


@pytest.mark.parametrize("meta", [{}, {"last_failure_at": "no-es-fecha"}, {"last_failure_at": None}])
def test_marca_ausente_o_invalida_no_cuenta_como_backoff(db, meta):
    s, t1, _, (a, b, *_rest) = db
    s.add(ConnectorState(tenant_id=t1.id, connector=COLLECTOR_NAME, company_id=a.id, feed_url=None,
                         consecutive_errors=5, metadata_=meta))
    _state(s, t1, b, NOW - timedelta(days=1))
    s.flush()
    assert [x.ticker for x in order_by_oldest_refresh(s, t1.id, [b, a], now=NOW)] == ["AAA", "BBB"]


def test_sin_errores_la_marca_vieja_no_cuenta(db):
    s, t1, _, (a, b, *_rest) = db
    _fail_state(s, t1, a, 0, NOW - timedelta(hours=1))
    _state(s, t1, b, NOW - timedelta(days=1))
    assert [x.ticker for x in order_by_oldest_refresh(s, t1.id, [b, a], now=NOW)] == ["AAA", "BBB"]


def test_fallo_con_fecha_naive_se_trata_como_utc(db):
    s, t1, _, (a, b, *_rest) = db
    s.add(ConnectorState(tenant_id=t1.id, connector=COLLECTOR_NAME, company_id=a.id, feed_url=None,
                         consecutive_errors=1, metadata_={"last_failure_at": "2026-12-07T11:00:00"}))
    s.flush()
    assert [x.ticker for x in order_by_oldest_refresh(s, t1.id, [a, b], now=NOW)] == ["BBB", "AAA"]


def test_record_collect_failure_crea_incrementa_y_no_guarda_el_mensaje(db):
    s, t1, _, (a, *_rest) = db
    record_collect_failure(s, a, t1.id, ValueError("secreto url?x=1"), now=NOW)
    s.flush()
    st = s.query(ConnectorState).filter_by(company_id=a.id).one()
    assert st.consecutive_errors == 1 and st.last_error == "ValueError"
    assert st.last_success_at is None and _naive(st.last_started_at) == _naive(NOW)
    assert st.metadata_["last_failure_at"] == NOW.isoformat()
    st.metadata_ = {**st.metadata_, "articles_seen": 4}
    later = NOW + timedelta(hours=2)
    record_collect_failure(s, a, t1.id, RuntimeError("x"), now=later)
    s.flush()
    assert st.consecutive_errors == 2 and st.last_error == "RuntimeError"
    assert st.metadata_ == {"last_failure_at": later.isoformat(), "articles_seen": 4}
    assert _naive(st.last_started_at) == _naive(NOW)


def test_actor_marca_fallo_y_sigue_con_las_demas(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(worker, "_session", lambda *a: db)
    first, second = MagicMock(), MagicMock()
    first.all.return_value = [SimpleNamespace(symbol="x")]
    second.all.return_value = [SimpleNamespace(id=1, ticker="BAD"), SimpleNamespace(id=2, ticker="OK")]
    db.scalars.side_effect = [first, second]
    monkeypatch.setattr(mod, "order_by_oldest_refresh", lambda _db, tenant, cs: cs)
    marked = []
    monkeypatch.setattr(mod, "record_collect_failure", lambda _db, c, tenant, exc: marked.append((c.ticker, tenant, type(exc).__name__)))

    def refresh(_db, c, tenant, **kw):
        if c.ticker == "BAD":
            raise ValueError("boom")
        return {"stored": []}

    monkeypatch.setattr("app.services.analyst_press_estimates.refresh_press_estimates", refresh)
    monkeypatch.setattr("app.services.guidance_backfill.ensure_backfill", lambda *a, **k: None)
    monkeypatch.setattr("app.services.estimate_accuracy.freeze_consensus", lambda *a, **k: None)
    monkeypatch.setattr("app.services.own_consensus.build_company_consensus", lambda *a, **k: {})
    out = worker.collect_analyst_estimates.fn(tenant_id=7, user_id="u")
    assert marked == [("BAD", 7, "ValueError")]
    assert out["stored"] == {"BAD": "ValueError", "OK": 0} and out["status"] == "ok"


def test_actor_si_falla_el_marcado_no_rompe_el_barrido(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(worker, "_session", lambda *a: db)
    first, second = MagicMock(), MagicMock()
    first.all.return_value = [SimpleNamespace(symbol="x")]
    second.all.return_value = [SimpleNamespace(id=1, ticker="BAD"), SimpleNamespace(id=2, ticker="OK")]
    db.scalars.side_effect = [first, second]
    monkeypatch.setattr(mod, "order_by_oldest_refresh", lambda _db, tenant, cs: cs)

    def broken(*a, **k):
        raise RuntimeError("db caida")

    monkeypatch.setattr(mod, "record_collect_failure", broken)
    monkeypatch.setattr("app.services.analyst_press_estimates.refresh_press_estimates",
                        lambda _db, c, tenant, **kw: (_ for _ in ()).throw(ValueError("x")) if c.ticker == "BAD" else {"stored": []})
    monkeypatch.setattr("app.services.guidance_backfill.ensure_backfill", lambda *a, **k: None)
    monkeypatch.setattr("app.services.estimate_accuracy.freeze_consensus", lambda *a, **k: None)
    monkeypatch.setattr("app.services.own_consensus.build_company_consensus", lambda *a, **k: {})
    out = worker.collect_analyst_estimates.fn(tenant_id=7, user_id="u")
    assert out["stored"] == {"BAD": "ValueError", "OK": 0}
