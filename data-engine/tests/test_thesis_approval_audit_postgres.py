"""Rastro de auditoria de approve/reject contra Postgres real (tenant_id int FK).

Gated al job Postgres: en sqlite el test del rastro usa un tenant_id en texto, que
Postgres rechazaria por la FK a tenants.id. Aqui el tenant es una fila real.
"""

from __future__ import annotations

from unittest import mock

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.entities import AuditLog, Company, Tenant, ThesisVersion
from app.services import thesis_approval_service as approval
from tests.test_0114_fk_ondelete import _scratch
from tests.test_alembic_chain import _url_postgres_ci
from tests.test_validate_not_valid_fks import _drop


def test_approve_and_reject_write_audit_rows_with_int_tenant_fk_in_ci_postgres():
    url = _url_postgres_ci()
    if not url:
        pytest.skip("solo en el job Postgres con CAVAAI_ORIGINAL_DATABASE_URL")
    scratch, scratch_url, admin = _scratch(url)
    try:
        engine = sa.create_engine(scratch_url)
        with Session(engine) as db, mock.patch(
            "app.services.thesis_knowledge_sync.sync_thesis_knowledge", return_value={}
        ):
            tenant = Tenant(external_id="aud-pg", name="A", status="active", metadata_={})
            db.add(tenant)
            db.flush()
            db.info["tenant_id"] = tenant.id
            db.info["user_id"] = "user-pg"
            company = Company(
                ticker="PGAUD", name="PGAUD", exchange="NASDAQ", currency="USD", sector="s",
                industry="i", company_type="holding", valuation_model="unassigned",
                special_sources=[], special_risks=[], factor_tags=[], tenant_id=tenant.id,
            )
            db.add(company)
            db.flush()
            thesis = ThesisVersion(
                company_id=company.id, version=7, status="final", thesis_markdown="# PRIVADO",
                executive_summary="r", rating="watch", tenant_id=tenant.id,
            )
            db.add(thesis)
            db.commit()

            approval.apply_approval_decision(db, thesis.id, "reject", via="api")
            approval.apply_approval_decision(db, thesis.id, "approve", via="api", actor="explicito")

            rows = db.scalars(sa.select(AuditLog).order_by(AuditLog.id)).all()
            assert [r.action for r in rows] == ["thesis.reject", "thesis.approve"]
            assert all(r.tenant_id == tenant.id and isinstance(r.tenant_id, int) for r in rows)
            assert [r.user_id for r in rows] == ["user-pg", "explicito"]
            assert rows[0].before_state == {"status": "final", "version": 7}
            assert rows[1].after_state == {"status": "published", "version": 7, "via": "api"}
            assert all(r.resource_id == str(thesis.id) for r in rows)
            assert "PRIVADO" not in str([r.before_state for r in rows] + [r.after_state for r in rows])
        engine.dispose()
    finally:
        _drop(admin, scratch)
