"""Cobertura de valoración de cartera y watchlist sin depender del LLM.

Auditoría 2026-12-14: valor justo en 1/7 posiciones y 26/55 de la
watchlist sin valoración. La causa no era el motor —en vivo ya rescata
con múltiplos de comparables inferidos y etiquetados cuando el modelo
sectorial no da cifra— sino que el lote (``resolve_fair_values``) solo
lee corridas PERSISTIDAS y la única vía que persistía era la generación
de tesis, bloqueada sin cuota del Cerebro. Sin tesis nueva, la fila
quedaba «sin datos» aunque hubiera hechos y comparables reales.

Este barrido es determinista y sin LLM: para cada empresa seguida
(cartera primero, luego watchlist no pausada) sin valor justo canónico,
o con la última corrida del motor vieja, ejecuta
``ValuationService.value_company`` y persiste el resultado con
``persist_output``. Lo que el motor no pueda valorar queda persistido
como ``insufficient_data``/``quema_de_caja`` con su motivo (N/D
declarado, p. ej. pre-revenue sin margen objetivo con fuente: no se
inventa cifra) y no se reintenta hasta pasados ``RETRY_NO_VALUE_DAYS``.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, Position, ValuationModel, WatchItem

logger = logging.getLogger(__name__)

#: Con valor justo, la corrida se refresca si la última del motor es más
#: vieja que esto (precio y hechos se mueven; una semana basta).
FRESH_DAYS = 7
#: Sin valor justo tras intentarlo, no se martillea a diario: los huecos
#: se cierran con ingestas nuevas, mismo criterio que el reintento de
#: tesis insuficientes (tracked_analysis.RETRY_INSUFFICIENT_DAYS).
RETRY_NO_VALUE_DAYS = 3
#: Tope por pasada y tenant: cartera (7) + watchlist (55) caben de sobra;
#: el tope protege de una watchlist enorme ocupando el worker.
DEFAULT_LIMIT = 80


def _has_positive_value(valuation: dict[str, Any]) -> bool:
    listed = valuation.get("listed_share_values")
    candidates = [valuation.get("expected_value"), valuation.get("base_value")]
    if isinstance(listed, dict):
        candidates += [listed.get("expected"), listed.get("base")]
    return any(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
        for value in candidates
    )


def _tracked_companies(db: Session, tenant: int) -> list[Company]:
    """Cartera primero (decidir hoy), luego watchlist no pausada, sin duplicados."""
    position_ids = list(
        db.scalars(
            select(Position.company_id)
            .where(Position.tenant_id == tenant, Position.quantity != 0)
            .order_by(Position.id)
        ).all()
    )
    symbols = [
        str(symbol).strip().upper()
        for symbol in db.scalars(
            select(WatchItem.symbol)
            .where(
                WatchItem.tenant_id == tenant,
                WatchItem.auto_analysis_enabled.is_(True),
            )
            .order_by(WatchItem.id)
        ).all()
        if str(symbol).strip()
    ]
    by_id: dict[int, Company] = {}
    by_ticker: dict[str, Company] = {}
    wanted_ids = list(dict.fromkeys(int(cid) for cid in position_ids))
    if wanted_ids or symbols:
        rows = db.scalars(
            select(Company).where(
                Company.delisted_at.is_(None),
                (Company.id.in_(wanted_ids or [-1]))
                | (Company.ticker.in_(symbols or ["__none__"])),
            )
        ).all()
        for company in rows:
            by_id[int(company.id)] = company
            by_ticker[str(company.ticker).strip().upper()] = company
    ordered: list[Company] = []
    seen: set[int] = set()
    for company_id in wanted_ids:
        company = by_id.get(company_id)
        if company is not None and int(company.id) not in seen:
            seen.add(int(company.id))
            ordered.append(company)
    for symbol in symbols:
        company = by_ticker.get(symbol)
        if company is not None and int(company.id) not in seen:
            seen.add(int(company.id))
            ordered.append(company)
    return ordered


def _latest_engine_run(db: Session, tenant: int, company_ids: list[int]) -> dict[int, datetime]:
    if not company_ids:
        return {}
    rows = db.execute(
        select(ValuationModel.company_id, func.max(ValuationModel.created_at))
        .where(
            ValuationModel.tenant_id == tenant,
            ValuationModel.company_id.in_(company_ids),
        )
        .group_by(ValuationModel.company_id)
    ).all()
    out: dict[int, datetime] = {}
    for company_id, created in rows:
        if created is None:
            continue
        out[int(company_id)] = (
            created.replace(tzinfo=UTC) if created.tzinfo is None else created.astimezone(UTC)
        )
    return out


def sweep_tracked_valuations(
    db: Session,
    *,
    limit: int = DEFAULT_LIMIT,
    today: date | None = None,
    service: Any | None = None,
) -> dict[str, Any]:
    """Persiste la valoración determinista de lo seguido sin valor justo fresco.

    Devuelve conteos por estado (nunca «todo fusionado» sin desglose):
    ``with_value`` / ``without_value`` (N/D persistido con motivo) /
    ``skipped_fresh`` / ``skipped_recent_attempt`` / ``failed``.
    """
    tenant = db.info.get("tenant_id")
    if tenant is None:
        return {"status": "skipped", "reason": "sin tenant"}
    today = today or date.today()
    companies = _tracked_companies(db, int(tenant))
    if not companies:
        return {
            "status": "ok", "tracked": 0, "evaluated": 0, "with_value": [],
            "without_value": [], "skipped_fresh": 0,
            "skipped_recent_attempt": 0, "failed": [],
        }
    from app.services.fair_value_service import resolve_fair_values

    readings = resolve_fair_values(db, companies, today=today)
    latest_run = _latest_engine_run(db, int(tenant), [int(c.id) for c in companies])
    now = datetime.now(UTC)

    def needs_run(company: Company) -> str | None:
        reading = readings.get(int(company.id)) or {}
        has_value = isinstance(reading.get("value"), (int, float)) and reading["value"] > 0
        run_at = latest_run.get(int(company.id))
        if run_at is None:
            return "sin_corrida"
        age_days = (now - run_at).days
        if has_value:
            return "corrida_vieja" if age_days >= FRESH_DAYS else None
        return "reintento" if age_days >= RETRY_NO_VALUE_DAYS else "intento_reciente"

    # Sin valor primero (es el hueco visible), cartera antes que watchlist
    # dentro de cada grupo: el orden de `companies` ya lo garantiza.
    pending: list[Company] = []
    refresh: list[Company] = []
    skipped_fresh = skipped_recent = 0
    for company in companies:
        need = needs_run(company)
        if need is None:
            skipped_fresh += 1
        elif need == "intento_reciente":
            skipped_recent += 1
        elif need == "corrida_vieja":
            refresh.append(company)
        else:
            pending.append(company)
    queue = (pending + refresh)[: max(0, limit)]

    if service is None:
        from app.services.valuation_service import ValuationService

        service = ValuationService()
    with_value: list[str] = []
    without_value: list[str] = []
    failed: list[str] = []
    for company in queue:
        ticker = str(company.ticker).upper()
        try:
            valuation = service.value_company(db, company)
            service.persist_output(db, company, valuation)
        except Exception:  # noqa: BLE001 - una empresa no rompe el barrido
            db.rollback()
            logger.warning("cobertura valoración: %s falló", ticker, exc_info=True)
            failed.append(ticker)
            continue
        (with_value if _has_positive_value(valuation) else without_value).append(ticker)
    logger.info(
        "cobertura valoración tenant=%s seguidas=%d con_valor=%d sin_valor=%d "
        "frescas=%d intento_reciente=%d fallos=%d",
        tenant, len(companies), len(with_value), len(without_value),
        skipped_fresh, skipped_recent, len(failed),
    )
    return {
        "status": "ok",
        "tracked": len(companies),
        "evaluated": len(queue),
        "with_value": with_value,
        "without_value": without_value,
        "skipped_fresh": skipped_fresh,
        "skipped_recent_attempt": skipped_recent,
        "failed": failed,
        "deferred": max(0, len(pending) + len(refresh) - len(queue)),
    }


__all__ = ["DEFAULT_LIMIT", "FRESH_DAYS", "RETRY_NO_VALUE_DAYS", "sweep_tracked_valuations"]
