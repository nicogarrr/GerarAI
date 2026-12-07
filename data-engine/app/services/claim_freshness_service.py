"""Frescura de las afirmaciones vivas: cuanto hace que alguien las reviso.

Solo lee ``claims.last_reviewed_at`` (la escriben los servicios de revision). Una
afirmacion sin revisar nunca se mide desde su creacion y se marca ``nunca_revisada``;
no se supone revisada. La antiguedad no dice si la afirmacion es verdadera, solo si
toca mirarla otra vez.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Claim, Company
from app.services.claim_scope import latest_thesis_version

DEFAULT_MONTHS = 12
DAYS_PER_MONTH = 30
STATEMENT_MAX = 300


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def build_claim_freshness(
    db: Session, company: Company, months: int = DEFAULT_MONTHS, now: datetime | None = None
) -> dict[str, Any]:
    now = _aware(now or datetime.now(UTC))
    limit_days = months * DAYS_PER_MONTH
    thesis = latest_thesis_version(db, company)
    # Mismo conjunto que claim_scope.live_claims (version vigente + sin version), con el
    # filtro de tenant explicito; no se carga la evidencia, no hace falta.
    live = or_(
        Claim.thesis_version_id.is_(None),
        Claim.thesis_version_id == thesis.id if thesis is not None else Claim.thesis_version_id.is_(None),
    )
    claims = db.scalars(
        select(Claim).where(Claim.company_id == company.id, live, *tenant_filters(db, Claim))
    ).all()
    items = []
    for claim in claims:
        reviewed = _aware(claim.last_reviewed_at) if claim.last_reviewed_at else None
        base = reviewed or _aware(claim.created_at)
        age = max((now - base).days, 0)
        if reviewed is None:
            state = "nunca_revisada"
        elif age >= limit_days:
            state = "caducada"
        else:
            state = "al_dia"
        items.append(
            {
                "claim_id": claim.id,
                "statement": (claim.statement or "")[:STATEMENT_MAX],
                "status": claim.status,
                "last_reviewed_at": reviewed.isoformat() if reviewed else None,
                "age_days": age,
                "age_basis": "last_reviewed_at" if reviewed else "created_at",
                "state": state,
            }
        )
    items.sort(key=lambda i: (-i["age_days"], i["claim_id"]))
    counts = {s: sum(1 for i in items if i["state"] == s) for s in ("al_dia", "caducada", "nunca_revisada")}
    return {
        "ticker": company.ticker,
        "as_of": now.isoformat(),
        "threshold_months": months,
        "counts": counts,
        "needs_review": counts["caducada"] + counts["nunca_revisada"],
        "claims": items,
        "note": (
            "Antiguedad desde la ultima revision registrada; las nunca revisadas se miden desde su "
            "creacion. No indica si la afirmacion es cierta, solo si toca revisarla."
        ),
    }
