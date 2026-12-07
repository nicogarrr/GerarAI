"""EV-5007 en collect_analyst_estimates: ninguna red corre con la transaccion de lectura abierta."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Tenant
from app.services import analyst_press_estimates as press
from app.services import guidance_backfill
from app.services.tx_release import release_read_transaction
from app.workers import dramatiq_app as worker


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine, expire_on_commit=False)() as session:
        tenant = Tenant(external_id="t", name="T")
        company = Company(ticker="AAA", name="AAA", exchange="NASDAQ", currency="USD", company_type="holding",
                          valuation_model="unassigned", cik="1234")
        session.add_all([tenant, company])
        session.commit()
        yield session, tenant, company
    engine.dispose()


def test_release_sin_transaccion_no_hace_commit():
    d = MagicMock()
    d.in_transaction.return_value, d.in_nested_transaction.return_value = False, False
    release_read_transaction(d)
    d.commit.assert_not_called()


def test_release_con_transaccion_hace_commit():
    d = MagicMock()
    d.in_transaction.return_value, d.in_nested_transaction.return_value = True, False
    release_read_transaction(d)
    d.commit.assert_called_once_with()


def test_release_dentro_de_savepoint_no_hace_commit():
    d = MagicMock()
    d.in_transaction.return_value, d.in_nested_transaction.return_value = True, True
    release_read_transaction(d)
    d.commit.assert_not_called()


def test_release_falla_cerrado_si_el_commit_falla():
    d = MagicMock()
    d.in_transaction.return_value, d.in_nested_transaction.return_value = True, False
    d.commit.side_effect = RuntimeError("commit roto")
    with pytest.raises(RuntimeError, match="commit roto"):
        release_read_transaction(d)


def test_refresh_press_estimates_libera_antes_de_la_red(db, monkeypatch):
    session, tenant, company = db
    seen = []

    async def fake_collect(*args, **kwargs):
        seen.append(session.in_transaction())
        return press.CollectReport()

    monkeypatch.setattr(press, "collect", fake_collect)
    out = press.refresh_press_estimates(session, company, tenant.id, max_articles=1, timeout=5.0)
    assert seen == [False]
    assert out["articles_seen"] == 0


def test_ensure_backfill_libera_antes_de_descargar(db):
    session, tenant, company = db
    seen = []

    def fetch(cik, today=None):
        seen.append(session.in_transaction())
        return {"filings": 0, "documents": []}

    out = guidance_backfill.ensure_backfill(session, company, tenant.id, fetch=fetch)
    assert seen == [False]
    assert out["status"] == "ok"


def test_ensure_backfill_sin_cik_no_descarga_ni_commit():
    d = MagicMock()
    out = guidance_backfill.ensure_backfill(d, SimpleNamespace(cik=""), 1, fetch=lambda *a, **k: pytest.fail("red"))
    assert out["status"] == "skipped"
    d.commit.assert_not_called()


def test_actor_no_usa_savepoint_alrededor_de_la_red(monkeypatch):
    d = MagicMock()
    monkeypatch.setattr(worker, "_session", lambda *a: d)
    first, second = MagicMock(), MagicMock()
    first.all.return_value, second.all.return_value = [SimpleNamespace(symbol="x")], [SimpleNamespace(id=1, ticker="AAA")]
    d.scalars.side_effect = [first, second]
    monkeypatch.setattr("app.services.analyst_press_estimates.refresh_press_estimates", lambda *a, **k: {"stored": []})
    monkeypatch.setattr("app.services.guidance_backfill.ensure_backfill", lambda *a, **k: None)
    monkeypatch.setattr("app.services.estimate_accuracy.freeze_consensus", lambda *a, **k: None)
    monkeypatch.setattr("app.services.own_consensus.build_company_consensus", lambda *a, **k: {})
    out = worker.collect_analyst_estimates.fn(tenant_id=7, user_id="u")
    assert out["status"] == "ok"
    d.begin_nested.assert_not_called()
    assert d.commit.call_count == 2
