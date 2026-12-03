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

    python -m app.services.value_metrics TENANT_ID [--universe]

Con ``--universe`` imprime ademas los conteos globales de los bloques
universe/trust/action/learning del metrics JSON. Definiciones validadas
contra entities.py (dic 2026):

- published/final: ``thesis_versions`` GLOBALES (todas las tenants), como el
  bloque universe del metrics JSON.
- ``companies_with_decision_fields_real``: empresas cuya published MAS
  RECIENTE es decision-completa (misma regla que la cobertura propia).
  La parte «inferida» (catalizadores por cadencia SEC/IR/earnings) NO sale
  de columnas: es etiquetado del curador y se queda fuera a proposito.
- ``claims_with_source_quality_known``: claims con ``source_quality``
  distinto de 'unknown'. Es un hecho de columna; el mapeo a
  ``trust.claims_with_source» del JSON lo decide el curador.
- ``claims_with_evidence``: claims distintos con al menos una fila en
  ``claim_evidence`` (la otra lectura posible de «con fuente»: evidencia
  materializada, no solo etiqueta de calidad). Global, sin filtro de
  tenant, como el resto del bloque universo.
- ``alerts_delivered_30d``: ``alert_deliveries`` con status 'delivered' en
  la ventana (literal verificado en notification_service.py).
- ``open_positions``: posiciones con quantity <> 0 de TODOS los tenants.
- ``published_theses_with_track_record``: published con fila en
  ``thesis_realized_returns`` (join por thesis_version_id).
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, union
from sqlalchemy.orm import Session

from app.models.entities import (
    AlertDelivery,
    Claim,
    ClaimEvidence,
    Company,
    Position,
    ThesisVersion,
    WatchItem,
)
from app.models.thesis_realized_return import ThesisRealizedReturn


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


@dataclass(frozen=True)
class UniverseMetrics:
    """Conteos globales del scorecard; nombres = hecho de columna medido."""

    companies: int
    published_theses: int
    companies_with_published_thesis: int
    final_theses_pending: int
    companies_with_final_thesis_pending: int
    companies_with_decision_fields_real: int
    claims: int
    claims_with_source_quality_known: int
    claims_with_evidence: int
    alerts_delivered_30d: int
    open_positions: int
    watch_items: int
    published_theses_with_track_record: int


def universe_metrics(db: Session, *, now: datetime | None = None) -> UniverseMetrics:
    """Conteos globales (universe/trust/action/learning). Sin escrituras."""
    now = now or datetime.now(UTC)
    window_start = now - timedelta(days=30)

    companies = db.scalar(select(func.count(Company.id))) or 0
    published_theses = (
        db.scalar(select(func.count(ThesisVersion.id)).where(ThesisVersion.status == "published")) or 0
    )
    companies_with_published = (
        db.scalar(
            select(func.count(func.distinct(ThesisVersion.company_id))).where(
                ThesisVersion.status == "published"
            )
        )
        or 0
    )
    final_pending = (
        db.scalar(select(func.count(ThesisVersion.id)).where(ThesisVersion.status == "final")) or 0
    )
    companies_with_final_pending = (
        db.scalar(
            select(func.count(func.distinct(ThesisVersion.company_id))).where(ThesisVersion.status == "final")
        )
        or 0
    )

    # Decision-completa real por empresa, sobre la published mas reciente.
    published_rows = db.execute(
        select(ThesisVersion)
        .where(ThesisVersion.status == "published")
        .order_by(ThesisVersion.company_id, ThesisVersion.version.desc())
    ).scalars()
    latest_by_company: dict[int, ThesisVersion] = {}
    for thesis in published_rows:
        latest_by_company.setdefault(thesis.company_id, thesis)
    decision_real = sum(1 for thesis in latest_by_company.values() if _is_decision_complete(thesis))

    claims_total = db.scalar(select(func.count(Claim.id))) or 0
    claims_source_known = (
        db.scalar(select(func.count(Claim.id)).where(Claim.source_quality != "unknown")) or 0
    )
    claims_with_evidence = db.scalar(select(func.count(func.distinct(ClaimEvidence.claim_id)))) or 0

    alerts_delivered = (
        db.scalar(
            select(func.count(AlertDelivery.id)).where(
                AlertDelivery.status == "delivered",
                AlertDelivery.created_at >= window_start,
            )
        )
        or 0
    )
    open_positions = db.scalar(select(func.count(Position.id)).where(Position.quantity != 0)) or 0
    watch_items = db.scalar(select(func.count(WatchItem.id))) or 0

    track_record = (
        db.scalar(
            select(func.count(func.distinct(ThesisRealizedReturn.thesis_version_id)))
            .join(ThesisVersion, ThesisRealizedReturn.thesis_version_id == ThesisVersion.id)
            .where(ThesisVersion.status == "published")
        )
        or 0
    )

    return UniverseMetrics(
        companies=companies,
        published_theses=published_theses,
        companies_with_published_thesis=companies_with_published,
        final_theses_pending=final_pending,
        companies_with_final_thesis_pending=companies_with_final_pending,
        companies_with_decision_fields_real=decision_real,
        claims=claims_total,
        claims_with_source_quality_known=claims_source_known,
        claims_with_evidence=claims_with_evidence,
        alerts_delivered_30d=alerts_delivered,
        open_positions=open_positions,
        watch_items=watch_items,
        published_theses_with_track_record=track_record,
    )


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if a != "--universe"]
    want_universe = "--universe" in argv[1:]
    if len(args) != 1:
        print("uso: python -m app.services.value_metrics TENANT_ID [--universe]", file=sys.stderr)
        return 2
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        coverage = tenant_coverage(db, int(args[0]))
        if want_universe:
            payload: dict[str, object] = {
                "tenant": asdict(coverage),
                "universe": asdict(universe_metrics(db)),
            }
        else:
            # Contrato de la primera version: JSON plano del tenant.
            payload = asdict(coverage)
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv))
