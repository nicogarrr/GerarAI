"""EV-5007 (C): aislamiento por empresa del actor con sesion REAL (sin MagicMock).

Sin savepoint, el rollback del except es el mecanismo de aislamiento; la marca de
fallo solo activa el backoff si se commitea; y la marca no cruza de tenant.
"""
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, ConnectorState, Tenant, WatchItem
from app.services.analyst_press_estimates import COLLECTOR_NAME, record_collect_failure
from app.workers import dramatiq_app as worker


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'iso.db'}")
    Base.metadata.create_all(engine)
    maker = sessionmaker(engine, autoflush=False, expire_on_commit=False)
    with maker() as s:
        t1, t2 = Tenant(external_id="a", name="A"), Tenant(external_id="b", name="B")
        s.add_all([t1, t2])
        s.flush()
        cos = [Company(ticker=t, name=t, exchange="NASDAQ", currency="USD", company_type="holding",
                       valuation_model="unassigned") for t in ("AAA", "BBB", "CCC")]
        s.add_all(cos)
        s.flush()
        s.add_all([WatchItem(tenant_id=t1.id, symbol=c.ticker) for c in cos])
        s.commit()
        ids = (t1.id, t2.id, {c.ticker: c.id for c in cos})
    monkeypatch.setattr(worker, "_session", lambda *a: maker())
    monkeypatch.setattr("app.services.guidance_backfill.ensure_backfill", lambda *a, **k: None)
    monkeypatch.setattr("app.services.estimate_accuracy.freeze_consensus", lambda *a, **k: None)
    monkeypatch.setattr("app.services.own_consensus.build_company_consensus", lambda *a, **k: {})
    yield maker, ids
    engine.dispose()


def _stub_refresh(monkeypatch, tenant_id, bad="BBB"):
    def refresh(db, company, tenant, **kw):
        # Lo pendiente de esta empresa: una fila escrita (flush) y sin commit.
        db.add(ConnectorState(tenant_id=tenant, connector=f"pend_{company.ticker}",
                              company_id=company.id, metadata_={}))
        db.flush()
        if company.ticker == bad:
            raise ValueError("boom")
        return {"stored": []}

    monkeypatch.setattr("app.services.analyst_press_estimates.refresh_press_estimates", refresh)


def test_w1_rollback_descarta_lo_pendiente_de_la_que_falla_y_conserva_lo_commiteado(env, monkeypatch):
    maker, (t1, _t2, ids) = env
    _stub_refresh(monkeypatch, t1)
    out = worker.collect_analyst_estimates.fn(tenant_id=t1, user_id="u")
    assert out["stored"] == {"AAA": 0, "BBB": "ValueError", "CCC": 0}
    with maker() as other:  # sesion distinta: solo ve lo commiteado
        connectors = {c for (c,) in other.execute(select(ConnectorState.connector))}
    assert "pend_AAA" in connectors and "pend_CCC" in connectors  # commits previos y posteriores intactos
    assert "pend_BBB" not in connectors                           # lo pendiente de BBB se descarto


def test_w2_la_marca_de_fallo_se_commitea_y_se_ve_desde_otra_sesion(env, monkeypatch):
    maker, (t1, _t2, ids) = env
    # La que falla es la ULTIMA: ningun commit posterior puede colar la marca por casualidad.
    _stub_refresh(monkeypatch, t1, bad="CCC")
    worker.collect_analyst_estimates.fn(tenant_id=t1, user_id="u")
    with maker() as other:
        st = other.scalars(select(ConnectorState).where(
            ConnectorState.tenant_id == t1, ConnectorState.connector == COLLECTOR_NAME,
            ConnectorState.company_id == ids["CCC"])).one()
        assert st.consecutive_errors == 1
        assert st.last_error == "ValueError"
        assert "last_failure_at" in st.metadata_


def test_w3_record_collect_failure_no_toca_el_otro_tenant(env):
    maker, (t1, t2, ids) = env
    with maker() as s:
        company = s.get(Company, ids["BBB"])
        s.add(ConnectorState(tenant_id=t2, connector=COLLECTOR_NAME, company_id=company.id,
                             consecutive_errors=3, last_error="Otro", metadata_={"k": 1}))
        s.commit()
        record_collect_failure(s, company, t1, ValueError("x"), now=datetime(2026, 12, 7, tzinfo=UTC))
        s.commit()
    with maker() as other:
        rows = {r.tenant_id: r for r in other.scalars(select(ConnectorState).where(
            ConnectorState.connector == COLLECTOR_NAME, ConnectorState.company_id == ids["BBB"]))}
    assert rows[t1].consecutive_errors == 1 and rows[t1].last_error == "ValueError"
    assert rows[t2].consecutive_errors == 3 and rows[t2].last_error == "Otro"
    assert rows[t2].metadata_ == {"k": 1}
