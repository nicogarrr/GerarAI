"""EV-5012: el barrido de estimaciones empieza por las empresas con la recogida mas antigua."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, ConnectorState, Tenant
from app.services import analyst_press_estimates as mod
from app.services.analyst_press_estimates import COLLECTOR_NAME, order_by_oldest_refresh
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
    monkeypatch.setattr(mod, "order_by_oldest_refresh",
                        lambda _db, tenant, cs: sorted(cs, key=lambda c: {"OLD": 0, "MID": 1, "NEW": 2}[c.ticker]))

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

    assert done == ["OLD"]
    assert out == {"actor": "collect_analyst_estimates", "status": "partial", "stored": {"OLD": 1},
                   "truncated": True, "skipped_companies": 2}
