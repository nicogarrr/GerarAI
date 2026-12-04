"""Consenso de recomendaciones de analistas: captura y servicio por tenant.

Alcance aprobado por Nico (4-dic-2026): SOLO su tenant, fuente Finnhub
/stock/recommendation, atribucion visible en cada respuesta, sin perfiles
publicos ni otros tenants. La licencia FREE de Finnhub es personal
(finnhub.io/terms-of-service, consultada 4-dic-2026: "strictly for personal
use", sin redistribucion del dato ni de derivados). Abrirlo a mas tenants o a
perfiles publicos requiere licencia comercial: el flag
``analyst_consensus_open_to_all`` (settings) es la puerta para ese caso
futuro; con False solo sirve el tenant personal de Nico.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.analyst_consensus_snapshot import (
    FINNHUB_ATTRIBUTION,
    AnalystConsensusSnapshot,
)
from app.models.entities import Company

# Tenant de Nico: unico autorizado mientras la licencia sea de uso personal.
PERSONAL_USE_TENANT_ID = 2


def consensus_allowed(tenant_id: int | None) -> bool:
    """True si el tenant puede capturar/ver snapshots de consenso de Finnhub."""
    if get_settings().analyst_consensus_open_to_all:
        return True  # solo tras licencia comercial (decision de Nico)
    return tenant_id == PERSONAL_USE_TENANT_ID


def _parse_period(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


async def capture_consensus(
    db: Session, company: Company, tenant_id: int, *, client: Any | None = None
) -> int:
    """Descarga /stock/recommendation y guarda los periodos nuevos del tenant.

    Devuelve cuantas filas creo (0 si todos los periodos ya estaban). Los
    snapshots son inmutables: un (tenant, empresa, periodo, fuente) existente
    nunca se reescribe.
    """
    if not consensus_allowed(tenant_id):
        raise PermissionError(f"consensus snapshots no autorizados para tenant {tenant_id}")
    if client is None:
        from app.services.connectors.finnhub import FinnhubClient

        client = FinnhubClient()
    rows = await client.recommendation(company.ticker)
    existing = {
        row[0]
        for row in db.execute(
            select(AnalystConsensusSnapshot.period).where(
                AnalystConsensusSnapshot.tenant_id == tenant_id,
                AnalystConsensusSnapshot.company_id == company.id,
                AnalystConsensusSnapshot.source == "finnhub",
            )
        )
    }
    created = 0
    for row in rows:
        period = _parse_period(row.get("period"))
        if period is None or period in existing:
            continue
        db.add(
            AnalystConsensusSnapshot(
                tenant_id=tenant_id,
                company_id=company.id,
                period=period,
                strong_buy=_as_int(row.get("strongBuy")),
                buy=_as_int(row.get("buy")),
                hold=_as_int(row.get("hold")),
                sell=_as_int(row.get("sell")),
                strong_sell=_as_int(row.get("strongSell")),
                source="finnhub",
                attribution=FINNHUB_ATTRIBUTION,
                payload=row,
            )
        )
        created += 1
    if created:
        db.commit()
    return created


def latest_consensus(db: Session, company: Company, tenant_id: int) -> dict[str, Any] | None:
    """Ultimo snapshot del tenant con atribucion visible; None si no hay o no aplica."""
    if not consensus_allowed(tenant_id):
        return None
    snap = (
        db.execute(
            select(AnalystConsensusSnapshot)
            .where(
                AnalystConsensusSnapshot.tenant_id == tenant_id,
                AnalystConsensusSnapshot.company_id == company.id,
            )
            .order_by(AnalystConsensusSnapshot.period.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    if snap is None:
        return None
    total = snap.strong_buy + snap.buy + snap.hold + snap.sell + snap.strong_sell
    return {
        "ticker": company.ticker,
        "period": snap.period.isoformat(),
        "strong_buy": snap.strong_buy,
        "buy": snap.buy,
        "hold": snap.hold,
        "sell": snap.sell,
        "strong_sell": snap.strong_sell,
        "firms": total,
        "source": snap.source,
        "attribution": snap.attribution,
        "captured_at": snap.created_at.isoformat() if snap.created_at else None,
    }
