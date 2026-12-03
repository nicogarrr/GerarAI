"""Cobertura propia del scorecard de valor (docs/value/README.md, seccion 3.1).

Mide, para un tenant, que parte de lo que ya tiene (cartera + watchlist)
muestra una tesis publicada en SU tenant al entrar, y cuantos de esos nombres
tienen la decision completa. Solo lectura: ninguna funcion de este modulo
escribe en la base de datos.

Consulta validada contra app/models/entities.py (dic 2026), tal como pide el
README antes de automatizarla:

- ``positions`` SI tiene ``tenant_id`` (TenantOwnedMixin) y asi lo consultan
  los demas servicios; ``quantity <> 0`` admite cortos, como define el README.
- ``watch_items`` tiene ``tenant_id`` y enlaza con ``companies`` por ticker
  (upper a ambos lados), no por company_id.
- ``thesis_versions`` tiene ``tenant_id`` y ``status``; solo cuenta
  ``published`` (las ``final`` pendientes de aprobacion no cuentan).
- Una empresa en cartera Y en watchlist cuenta una sola vez (union).

«Decision completa» (dimension decision del scorecard): la tesis publicada
tiene valor esperado, margen de seguridad, catalizadores y criterios de
invalidacion (texto o reglas estructuradas). El veredicto (``rating``) no se
exige aqui: tiene default ``watch`` y siempre esta presente, asi que no
discrimina; queda anotado para no confundir al lector del JSON.

CLI (solo lectura, imprime JSON para docs/value/metrics-AAAA-MM-DD.json):

    python -m app.services.value_metrics TENANT_ID
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass

from sqlalchemy import func, select, union
from sqlalchemy.orm import Session

from app.models.entities import (
    Company,
    Position,
    ThesisVersion,
    WatchItem,
)


@dataclass(frozen=True)
class TenantCoverage:
    """Conteos crudos de un tenant; el scorecard decide como presentarlos."""

    holdings_total: int
    holdings_with_published_thesis: int
    holdings_with_decision_fields: int


def _held_company_ids(db: Session, tenant_id: int) -> set[int]:
    """Empresas con posicion abierta (quantity <> 0) o en watchlist del tenant."""
    from_portfolio = select(Position.company_id).where(
        Position.tenant_id == tenant_id,
        Position.quantity != 0,
    )
    from_watchlist = (
        select(Company.id)
        .join(WatchItem, func.upper(Company.ticker) == func.upper(WatchItem.symbol))
        .where(WatchItem.tenant_id == tenant_id)
    )
    rows = db.execute(union(from_portfolio, from_watchlist)).scalars().all()
    return {int(company_id) for company_id in rows}


def _is_decision_complete(thesis: ThesisVersion) -> bool:
    """Veredicto aparte (siempre presente): valor, margen, catalizadores e invalidacion."""
    return (
        thesis.expected_value is not None
        and thesis.margin_of_safety is not None
        and bool(thesis.catalysts)
        and bool(thesis.invalidation_criteria or thesis.invalidation_rules)
    )


def tenant_coverage(db: Session, tenant_id: int) -> TenantCoverage:
    """Conteos de cobertura propia de un tenant. Sin escrituras."""
    held = _held_company_ids(db, tenant_id)
    if not held:
        return TenantCoverage(0, 0, 0)
    published = db.execute(
        select(ThesisVersion)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.company_id.in_(sorted(held)),
            ThesisVersion.status == "published",
        )
        .order_by(ThesisVersion.company_id, ThesisVersion.version.desc())
    ).scalars()
    # Cuenta EMPRESAS distintas, no versiones: con 2 published de la misma
    # empresa los contadores nunca superan holdings_total. La decision se
    # evalua sobre la published mas reciente (la que veria el usuario).
    latest_by_company: dict[int, ThesisVersion] = {}
    for thesis in published:
        latest_by_company.setdefault(thesis.company_id, thesis)
    with_published = len(latest_by_company)
    with_decision = sum(1 for thesis in latest_by_company.values() if _is_decision_complete(thesis))
    return TenantCoverage(len(held), with_published, with_decision)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("uso: python -m app.services.value_metrics TENANT_ID", file=sys.stderr)
        return 2
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        coverage = tenant_coverage(db, int(argv[1]))
    print(json.dumps(asdict(coverage), ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv))
