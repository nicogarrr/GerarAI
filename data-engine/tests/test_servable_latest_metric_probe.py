"""Sonda: desfase fmv vs calculated_metrics."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.core.database  # noqa: F401
import app.models  # noqa: F401
from app.models import CalculatedMetric, Company, Tenant
from app.models.entities import Base
from app.services.long_term_model_service import _servable_latest_metric


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _mk(db, tenant, company, value, status, when, fy=2025):
    m = CalculatedMetric(
        tenant_id=tenant.id, company_id=company.id, metric="wacc",
        value=value, unit="decimal", period=f"{when:%Y-%m-%d}", fiscal_year=fy,
        status=status, formula="wacc", calculation_trace={}, created_at=when,
    )
    db.add(m)
    return m


def test_run_unavailable_reciente_tapa_un_ok_viejo(db):
    t = Tenant(external_id="t", name="t", metadata_={})
    c = Company(ticker="S2", name="S2", exchange="NASDAQ", company_type="company", valuation_model="standard")
    db.add_all([t, c]); db.flush()
    now = datetime.now(UTC)
    _mk(db, t, c, Decimal("0.08"), "ok", now - timedelta(days=2))
    _mk(db, t, c, None, "unavailable", now)
    db.commit()
    db.info["tenant_id"] = t.id
    assert _servable_latest_metric(db, c.id, "wacc") is None


def test_run_ok_reciente_si_se_sirve(db):
    t = Tenant(external_id="t", name="t", metadata_={})
    c = Company(ticker="S2", name="S2", exchange="NASDAQ", company_type="company", valuation_model="standard")
    db.add_all([t, c]); db.flush()
    now = datetime.now(UTC)
    _mk(db, t, c, None, "unavailable", now - timedelta(days=2))
    _mk(db, t, c, Decimal("0.08"), "ok", now)
    db.commit()
    db.info["tenant_id"] = t.id
    assert _servable_latest_metric(db, c.id, "wacc").value == Decimal("0.08")
