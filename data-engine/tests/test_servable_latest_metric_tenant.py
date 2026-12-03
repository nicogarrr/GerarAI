"""_servable_latest_metric y el aislamiento por tenant.

Mismo patron que #6495 (traceable_wacc): companies es global y
calculated_metrics TenantOwned; sin predicado explicito, una sesion sin
criteria servia el ultimo run de CUALQUIER tenant. Unico caller
[leido 3-dic]: LongTermModelService.build, siempre con tenant en sesion
(generacion de tesis: thesis_job_service:793; API companies: middleware).

Mutante asociado: quitar el tenant_filters hace fallar
test_sin_tenant_no_sirve_el_run_de_otro_tenant (no levantaria y serviria
el run ajeno).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.core.database  # noqa: F401  (registra el hook do_orm_execute)
import app.models  # noqa: F401  (register every table on Base.metadata)
from app.models import CalculatedMetric, Company, Tenant
from app.models.entities import Base
from app.services.long_term_model_service import _servable_latest_metric


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _seed(db: Session):
    t1 = Tenant(external_id="t1", name="t1", metadata_={})
    t2 = Tenant(external_id="t2", name="t2", metadata_={})
    company = Company(
        ticker="SONDA2",
        name="Sonda2 Co",
        exchange="NASDAQ",
        company_type="company",
        valuation_model="standard",
    )
    db.add_all([t1, t2, company])
    db.flush()
    now = datetime.now(UTC)
    own = CalculatedMetric(
        tenant_id=t1.id,
        company_id=company.id,
        metric="wacc",
        value=Decimal("0.07000000"),
        unit="decimal",
        period="2026-12-01",
        status="ok",
        formula="wacc",
        calculation_trace={},
        created_at=now - timedelta(hours=1),
    )
    other_newer = CalculatedMetric(
        tenant_id=t2.id,
        company_id=company.id,
        metric="wacc",
        value=Decimal("0.12000000"),
        unit="decimal",
        period="2026-12-01",
        status="ok",
        formula="wacc",
        calculation_trace={},
        created_at=now,
    )
    db.add_all([own, other_newer])
    db.commit()
    return t1, t2, company


def test_con_tenant_sirve_solo_el_propio(db: Session):
    """El run mas reciente es del OTRO tenant: con aislamiento se sirve el
    propio aunque sea mas viejo. El resultado con criteria ya era este; el
    predicado lo garantiza si el criteria se pierde."""
    t1, _t2, company = _seed(db)
    db.info["tenant_id"] = t1.id
    served = _servable_latest_metric(db, company.id, "wacc")
    assert served is not None
    assert float(served.value) == pytest.approx(0.07)


def test_predicado_explicito_aun_sin_criteria_global(db: Session):
    """Segunda capa probada sola: con tenant puesto pero el hook
    do_orm_execute desregistrado (criteria perdido), el predicado explicito
    sigue sirviendo SOLO el run del tenant (0,07 propio, no el 0,12 ajeno
    mas reciente). Mata el mutante ``*tenant_filters(...)[:0]``: llama a
    tenant_filters pero no anade el predicado; con criteria activo no se
    nota, sin criteria sirve el run ajeno."""
    from contextlib import contextmanager

    from sqlalchemy import event

    from app.core import database as _database

    @contextmanager
    def _sin_criteria():
        event.remove(Session, "do_orm_execute", _database._scope_tenant_queries)
        try:
            yield
        finally:
            event.listen(Session, "do_orm_execute", _database._scope_tenant_queries)

    t1, _t2, company = _seed(db)
    db.info["tenant_id"] = t1.id
    with _sin_criteria():
        served = _servable_latest_metric(db, company.id, "wacc")
    assert served is not None
    assert float(served.value) == pytest.approx(0.07)


def test_sin_tenant_no_sirve_el_run_de_otro_tenant(db: Session, monkeypatch):
    """SIN tenant en la sesion y con auth obligatoria (como en prod) falla
    cerrado: no se sirve el run mas reciente de otro tenant."""
    import types

    import app.core.tenancy as tenancy

    _t1, _t2, company = _seed(db)
    assert "tenant_id" not in db.info
    # El conftest fija RESEARCH_AUTH_REQUIRED=false (entorno test); el
    # fail-closed se mide con auth obligatoria, como en prod.
    monkeypatch.setattr(
        tenancy,
        "get_settings",
        lambda: types.SimpleNamespace(
            research_auth_required=True, is_production=False
        ),
    )
    with pytest.raises(RuntimeError, match="Tenant context is required"):
        _servable_latest_metric(db, company.id, "wacc")
