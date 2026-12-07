"""Sonda: los workers no procesan tenants inactivos (caches/jobs).

Un tenant suspendido o borrado no puede recibir trabajo en segundo plano:
_session (arranque de cada actor) exige tenant activo y el barrido
tenant_contexts solo encola tenants "active". Sin esto, un tenant dado de
baja seguiria gastando cuota LLM y tocando caches (vector 17 en diferido).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal, init_db
from app.models import Tenant
from app.workers import dramatiq_app


@pytest.fixture()
def tenants():
    init_db()
    db = SessionLocal()
    for external_id, name, status, created_by in (
        ("sonda-activo", "Activo", "active", "user-1"),
        ("sonda-suspendido", "Suspendido", "suspended", "user-2"),
        ("sonda-sin-dueno", "Sin dueno", "active", None),
    ):
        if db.scalar(select(Tenant).where(Tenant.external_id == external_id)) is None:
            db.add(
                Tenant(
                    external_id=external_id,
                    name=name,
                    status=status,
                    metadata_={"created_by": created_by} if created_by else {},
                )
            )
    db.commit()
    ids = {
        row.external_id: row.id
        for row in db.scalars(select(Tenant).where(Tenant.external_id.like("sonda-%")))
    }
    db.close()
    yield ids
    db = SessionLocal()
    for row in db.scalars(select(Tenant).where(Tenant.external_id.like("sonda-%"))):
        db.delete(row)
    db.commit()
    db.close()


def test_session_rechaza_tenant_inactivo_y_ausente(tenants):
    with pytest.raises(ValueError, match="Active tenant"):
        dramatiq_app._session(tenants["sonda-suspendido"], "user-2")
    with pytest.raises(ValueError, match="Active tenant"):
        dramatiq_app._session(99999999, "user-2")


def test_session_acepta_tenant_activo_y_fija_contexto(tenants):
    db = dramatiq_app._session(tenants["sonda-activo"], "user-1")
    try:
        assert db.info["tenant_id"] == tenants["sonda-activo"]
        assert db.info["user_id"] == "user-1"
    finally:
        db.close()


def test_barrido_solo_encola_tenants_activos_con_dueno(tenants):
    contexts = dramatiq_app.tenant_contexts()
    tenant_ids = [tenant_id for tenant_id, _ in contexts]
    assert tenants["sonda-activo"] in tenant_ids
    assert tenants["sonda-suspendido"] not in tenant_ids
    assert tenants["sonda-sin-dueno"] not in tenant_ids
