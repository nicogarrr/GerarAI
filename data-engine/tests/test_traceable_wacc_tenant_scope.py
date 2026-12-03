"""traceable_wacc / ensure_traceable_wacc y el aislamiento por tenant.

La compania es GLOBAL (companies no es TenantOwned) pero calculated_metrics
si lo es: dos tenants pueden tener un WACC distinto de la MISMA empresa.
Sonda original (3-dic, pedida por el padre): sin predicado explicito, una
sesion sin tenant leia el WACC mas reciente de CUALQUIER tenant. Estos tests
fijan el cierre: predicado tenant_filters en ambas funciones.

Mutante asociado: quitar el tenant_filters de traceable_wacc hace fallar
test_sesion_sin_tenant_no_lee_cruzado (volveria a devolver 0,12 en vez de
levantar); quitar el de ensure_traceable_wacc hace fallar
test_ensure_sin_tenant_no_da_por_bueno_el_wacc_ajeno.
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
from app.valuation.engines.base import traceable_wacc


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _seed_two_tenants_one_company(db: Session):
    t1 = Tenant(external_id="t1", name="t1", metadata_={})
    t2 = Tenant(external_id="t2", name="t2", metadata_={})
    company = Company(
        ticker="SONDA",
        name="Sonda Co",
        exchange="NASDAQ",
        company_type="company",
        valuation_model="standard",
    )
    db.add_all([t1, t2, company])
    db.flush()
    now = datetime.now(UTC)
    older = CalculatedMetric(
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
    newer = CalculatedMetric(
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
    db.add_all([older, newer])
    db.commit()
    return t1, t2, company


def test_sesion_con_tenant_solo_ve_su_wacc(db: Session):
    """Con tenant en la sesion el resultado es el de siempre: tenant 1 recibe
    su 0,07 aunque el 0,12 del tenant 2 sea mas reciente (criteria +
    predicado explicito coinciden)."""
    t1, _t2, company = _seed_two_tenants_one_company(db)
    db.info["tenant_id"] = t1.id
    assert traceable_wacc(db, company) == pytest.approx(0.07)


def test_sesion_sin_tenant_no_lee_cruzado(db: Session, monkeypatch):
    """SIN tenant en la sesion y con auth obligatoria (como en prod),
    tenant_filters falla cerrado: no se devuelve el WACC de otro tenant,
    se levanta."""
    import types

    import app.core.tenancy as tenancy

    _t1, _t2, company = _seed_two_tenants_one_company(db)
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
        traceable_wacc(db, company)


def test_ensure_sin_tenant_no_da_por_bueno_el_wacc_ajeno(db: Session, monkeypatch):
    """ensure_traceable_wacc SIN tenant en la sesion y con auth obligatoria
    (como en prod) falla cerrado: sin el predicado, veria el WACC del tenant
    2 y se saltaria el refresco propio (mutante que lo quita: no levanta y
    devuelve None)."""
    import types

    import app.core.tenancy as tenancy
    from app.services import wacc_input_service

    _t1, _t2, company = _seed_two_tenants_one_company(db)
    assert "tenant_id" not in db.info
    monkeypatch.setattr(
        tenancy,
        "get_settings",
        lambda: types.SimpleNamespace(
            research_auth_required=True, is_production=False
        ),
    )
    with pytest.raises(RuntimeError, match="Tenant context is required"):
        wacc_input_service.ensure_traceable_wacc(db, company)


from contextlib import contextmanager

from sqlalchemy import event

from app.core import database as _database


@contextmanager
def _sin_criteria_global():
    """Desregistra el hook do_orm_execute (el "criteria perdido" del
    docstring de traceable_wacc) y lo restaura al salir. Con tenant en la
    sesion pero sin hook, SOLO el predicado explicito aísla al tenant."""
    event.remove(Session, "do_orm_execute", _database._scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _database._scope_tenant_queries)


def test_predicado_explicito_aun_sin_criteria_global(db: Session):
    """Defensa en profundidad: con tenant puesto pero el criteria global
    DESACTIVADO para la consulta (execution_options include_all_tenants, la
    escotilla del hook do_orm_execute para mantenimiento), el predicado
    explicito de traceable_wacc sigue aislando: tenant 1 recibe su 0,07 y
    no el 0,12 mas reciente del tenant 2.

    Mata el mutante ``*tenant_filters(db, CalculatedMetric)[:0]`` (llama a
    tenant_filters pero no anade el predicado): con criteria activo el
    resultado no cambia y el mutante sobrevive; sin criteria lee cruzado.
    """
    t1, _t2, company = _seed_two_tenants_one_company(db)
    db.info["tenant_id"] = t1.id
    with _sin_criteria_global():
        assert traceable_wacc(db, company) == pytest.approx(0.07)


def test_ensure_sin_criteria_global_no_se_fia_del_wacc_ajeno(db: Session, monkeypatch):
    """Misma segunda capa en ensure_traceable_wacc: con criteria global
    desactivado, el tenant 2 NO da por bueno el WACC del tenant 1: refresca
    el suyo. El mutante [:0] devolveria None sin refrescar."""
    from app.services import wacc_input_service

    # El tenant 2 NO tiene WACC propio: solo existe el del tenant 1.
    _t1, t2, company = _seed_two_tenants_one_company(db)
    db.query(CalculatedMetric).filter(CalculatedMetric.tenant_id == t2.id).delete()
    db.commit()
    db.info["tenant_id"] = t2.id
    llamadas = []

    async def _rec(self, db, company, *, shared=None):
        llamadas.append(company.id)
        return None

    monkeypatch.setattr(wacc_input_service.WaccInputService, "refresh", _rec)
    with _sin_criteria_global():
        wacc_input_service.ensure_traceable_wacc(db, company)
    assert llamadas == [company.id], (
        "con criteria perdido y sin predicado propio, ensure daria por bueno "
        "el WACC del otro tenant y NO refrescaria"
    )


def test_ensure_no_refresca_si_el_tenant_ya_tiene_wacc(db: Session, monkeypatch):
    """El camino feliz no cambia: el propio tenant tiene WACC ok, no se
    refresca (devuelve None sin tocar la red)."""
    from app.services import wacc_input_service

    _t1, t2, company = _seed_two_tenants_one_company(db)
    db.info["tenant_id"] = t2.id

    async def _boom(self, db, company, *, shared=None):
        raise AssertionError("no debe refrescar: el tenant ya tiene WACC")

    monkeypatch.setattr(wacc_input_service.WaccInputService, "refresh", _boom)
    assert wacc_input_service.ensure_traceable_wacc(db, company) is None
