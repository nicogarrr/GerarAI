"""Invalidate a declared cash review when its source data changes."""

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id
from app.models import PersonalFinanceSettings


def invalidate_finance_snapshot(db: Session) -> None:
    tenant = session_tenant_id(db)
    if tenant is None:
        return
    db.execute(
        update(PersonalFinanceSettings)
        .where(PersonalFinanceSettings.tenant_id == tenant)
        .values(pending_reviewed=False)
    )
