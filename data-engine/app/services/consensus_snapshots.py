"""Consenso de recomendaciones de analistas: captura y servicio por tenant.

Alcance restringido por decision del agente (4-dic-2026), pendiente de
confirmar por Nico: Nico pidio consenso estructurado y autorizo crear
cuentas gratuitas; la restriccion a SOLO su tenant y a Finnhub
/stock/recommendation la propuso el agente y aun no la ha confirmado. La
lectura de la licencia FREE de Finnhub como de uso personal
(finnhub.io/terms-of-service, consultada 4-dic-2026: "strictly for personal
use", sin redistribucion del dato ni de derivados) es interpretacion del
agente, no verificada con Finnhub. Medido 7-dic-2026 (GET de prueba, clave gratis): /stock/recommendation
devuelve HTTP 200 y 4 periodos (AAPL), aunque la tabla de precios lo liste en planes de pago. Abrirlo a mas tenants o a perfiles
publicos requiere licencia comercial: el flag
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

# Tenant de Nico: unico autorizado mientras no se confirme licencia comercial.
PERSONAL_USE_TENANT_ID = 2


def consensus_allowed(tenant_id: int | None) -> bool:
    """True si el tenant puede capturar/ver snapshots de consenso de Finnhub."""
    if get_settings().analyst_consensus_open_to_all:
        return True  # solo tras licencia comercial (pendiente de confirmar por Nico)
    return tenant_id == PERSONAL_USE_TENANT_ID


def _parse_period(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _as_int(value: Any) -> int | None:
    """Entero publicado por la fuente; None si no lo publica (ausente != 0).

    Veracidad de dinero (escaneo de seguridad semanal, 6-dic-2026): antes
    ``int(value or 0)`` convertia un dato AUSENTE en "0 analistas". Un valor
    ilegible tampoco es un 0: se trata como ausente.
    """
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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
    """Ultimo snapshot del tenant con atribucion visible; None si no hay o no aplica.

    La guarda de tenant es interna y aditiva al filtro de la consulta: aunque
    el tenant tuviera filas (p.ej. escritas con el flag abierto y cerrado
    despues), con el flag cerrado solo lee el tenant personal."""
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
    # Total de firmas: si la fuente no publico alguna categoria, el total
    # es desconocido (None, la API lo sirve como null/N-D), no una suma que
    # oculta el hueco.
    counts = [snap.strong_buy, snap.buy, snap.hold, snap.sell, snap.strong_sell]
    present = [c for c in counts if c is not None]
    total = sum(present) if len(present) == len(counts) else None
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


def capture_tracked_consensus() -> dict[str, Any]:
    """Captura diaria del consenso de Finnhub para las companias seguidas
    (watchlist + cartera) del tenant personal.

    Disparo del scheduler (cron consensus_snapshots_daily). No es no-op por
    defecto: con ``analyst_consensus_daily_capture_enabled`` (True por
    defecto, apagable sin tocar codigo) hace 1 llamada Finnhub por ticker
    seguido (0 EUR en licencia personal). Un fallo de red de Finnhub en una
    empresa no frena a las demas: se anota y se sigue."""
    from app.core.database import SessionLocal
    from app.services.async_bridge import run_from_any_context
    from app.services.insider_monitor import watchlist_tickers

    if not get_settings().analyst_consensus_daily_capture_enabled:
        return {"skipped": True, "reason": "flag analyst_consensus_daily_capture_enabled apagado"}
    if not get_settings().analyst_consensus_daily_capture_enabled:
        return {"skipped": True, "reason": "analyst_consensus_daily_capture_enabled apagado"}
    if not consensus_allowed(PERSONAL_USE_TENANT_ID):
        return {"skipped": True, "reason": "tenant no autorizado"}
    created = 0
    failed: list[str] = []
    with SessionLocal() as db:
        tickers = sorted(watchlist_tickers(db, PERSONAL_USE_TENANT_ID))
        for ticker in tickers:
            company = db.execute(
                select(Company).where(Company.ticker == ticker)
            ).scalars().first()
            if company is None:
                continue
            try:
                created += run_from_any_context(
                    capture_consensus(db, company, PERSONAL_USE_TENANT_ID)
                )
            except Exception:
                db.rollback()
                failed.append(ticker)
    return {"captured": created, "tickers": len(tickers), "failed": failed}
