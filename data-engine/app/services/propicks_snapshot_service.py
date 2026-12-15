"""Monthly frozen ProPicks snapshot: the point-in-time record a future
backtest needs. Written once per tenant and month, never updated.

Stores every company that passes the funnel with its score, the metrics the
funnel used and the latest stored price with its date. Prices that are
missing stay None. A snapshot with no passing company is not stored: an empty
month is not evidence, and it would block the real one."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice
from app.models.propick_snapshot import PropickSnapshot
from app.services.propicks_funnel_service import FUNNEL_VERSION, run_funnel

# Suelo de completitud para quemar el mes (el primer congelado gana y no se
# edita): en produccion hubo cohortes de 1 y 7 picks sobre un universo de
# ~2.138 porque el tenant aun no tenia metricas ingeridas; ese mes quedo
# congelado asi para siempre. Por debajo del suelo no se congela y el job
# diario lo reintenta cuando los datos esten. 1% del universo (sano: 13-20%).
MIN_PASSED_FRACTION = 0.01
MIN_PRICE_COVERAGE = 0.5
# Frescura de entrada: en prod hubo precios de entrada de hasta 65 dias
# (49 picks >7 dias). Una cohorte cuya mayoria entra con precio viejo no
# mide la seleccion, mide el pasado: no quema el mes y se reintenta cuando
# la ingesta de precios este al dia.
MIN_FRESH_PRICE_COVERAGE = 0.5
FRESH_PRICE_MAX_AGE_DAYS = 7


def rules_fingerprint(params: dict) -> str:
    """Huella de las reglas ex ante: version + params canonicos.

    FUNNEL_VERSION es una constante manual; si alguien toca pesos/gates sin
    subirla, la huella cambia igual y la cohorte lo delata.
    """
    canonical = json.dumps(
        {"funnel_version": FUNNEL_VERSION, "params": params},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def freeze_monthly_snapshot(db: Session, *, now: datetime | None = None) -> PropickSnapshot | None:
    now = now or datetime.now(UTC)
    month = now.strftime("%Y-%m")
    existing = db.scalar(select(PropickSnapshot).where(PropickSnapshot.month == month))
    if existing is not None:
        return existing  # immutable: the first freeze of the month wins
    results, stats = run_funnel(db, top_n=100)
    passed = [r for r in results if r.passed and r.score is not None]
    if not passed:
        return None
    min_passed = max(1, math.ceil(MIN_PASSED_FRACTION * (stats["universe_size"] or 0)))
    if len(passed) < min_passed:
        return None  # datos incompletos: no quemar el mes, reintentar manana
    ids = [r.company_id for r in passed]
    companies = {c.id: c for c in db.scalars(select(Company).where(Company.id.in_(ids))).all()}
    # Solo el ultimo cierre con dato por empresa: recorrer toda la historia
    # (~100 empresas x todos sus cierres) para descartar todo menos uno por
    # empresa es un orden de magnitud mas filas de las necesarias.
    latest = (
        select(
            MarketPrice.company_id.label("company_id"),
            MarketPrice.close.label("close"),
            MarketPrice.date.label("date"),
            MarketPrice.quote_currency.label("quote_currency"),
            func.row_number()
            .over(
                partition_by=MarketPrice.company_id,
                order_by=(MarketPrice.date.desc(), MarketPrice.id.desc()),
            )
            .label("rn"),
        )
        .where(MarketPrice.company_id.in_(ids), MarketPrice.close.isnot(None))
        .subquery()
    )
    prices = {
        row.company_id: row
        for row in db.execute(
            select(latest.c.company_id, latest.c.close, latest.c.date,
                   latest.c.quote_currency).where(latest.c.rn == 1)
        )
    }
    picks = []
    for ex_ante_rank, r in enumerate(
        sorted(passed, key=lambda x: (-(x.score or 0.0), x.company_id)), start=1
    ):
        c = companies.get(r.company_id)
        if c is None:
            continue  # su rank ex ante queda hueco: no se renumera la cohorte
        p = prices.get(r.company_id)
        # La unidad del precio congelado es la de la fila de precio
        # (quote_currency, p. ej. GBp en Londres), no solo la de la ficha:
        # con la ficha sin divisa, 855 precios salian en N/D en el track
        # record aunque el proveedor si declaraba la unidad.
        from app.valuation.currency import canonical_currency_code, is_currency_code

        declared = str(getattr(p, "quote_currency", "") or "").strip() if p else ""
        company_ccy = (c.currency or "").strip()
        currency = (
            canonical_currency_code(declared) if declared and is_currency_code(declared)
            else canonical_currency_code(company_ccy) if company_ccy and is_currency_code(company_ccy)
            else None
        )
        picks.append(
            {
                # company_id + rank: identidad estable ante renombrados de
                # ticker y rank ex ante explicito (antes solo el orden).
                "company_id": c.id,
                "rank": ex_ante_rank,
                "ticker": c.ticker,
                "name": c.name,
                "currency": currency,
                **({} if currency else {"currency_note": "divisa no declarada"}),
                "score": r.score,
                "metrics": {k: v for k, v in r.metrics.items() if k != "rank"},
                "price": float(p.close) if p is not None else None,
                "price_date": p.date.isoformat() if p is not None else None,
            }
        )
    with_price = sum(1 for p in picks if p["price"] is not None)
    if len(picks) < min_passed:
        # Las companias que pasaron pero ya no existen no cuentan como
        # cohorte: por debajo del suelo tampoco se quema el mes (y una
        # cohorte vacia jamas: quemaria el mes sin evidencia).
        return None
    if with_price / len(picks) < MIN_PRICE_COVERAGE:
        return None  # sin precios de entrada no hay track record que congelar
    fresh = sum(
        1
        for p in picks
        if p["price_date"]
        and (now.date() - datetime.fromisoformat(p["price_date"]).date()).days
        <= FRESH_PRICE_MAX_AGE_DAYS
    )
    if fresh / len(picks) < MIN_FRESH_PRICE_COVERAGE:
        return None  # entrada vieja en mayoria: no quemar el mes, reintentar
    row = PropickSnapshot(
        month=month,
        as_of=now,
        funnel_version=FUNNEL_VERSION,
        universe_size=stats["universe_size"],
        # passed_count = picks realmente congelados (la cohorte que se
        # medira); el conteo del embudo queda en completeness.
        passed_count=len(picks),
        payload={
            "params": stats["params"],
            "rules_fingerprint": rules_fingerprint(stats["params"]),
            "completeness": {
                "funnel_passed_count": stats["passed_count"],
                "price_coverage": with_price / len(picks),
                "fresh_price_coverage": fresh / len(picks),
                "stale_entry_prices_gt_7d": sum(
                    1
                    for p in picks
                    if p["price_date"]
                    and (now.date() - datetime.fromisoformat(p["price_date"]).date()).days > 7
                ),
            },
            "picks": picks,
        },
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Otro proceso congelo el mes a la vez: gana el primero y no se sobrescribe.
        db.rollback()
        winner = db.scalar(select(PropickSnapshot).where(PropickSnapshot.month == month))
        if winner is None:
            raise
        return winner
    db.refresh(row)
    return row
