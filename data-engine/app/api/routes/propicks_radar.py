"""Radar ProPicks+DCA (lectura): oportunidades del universo escaneado.

GET-only: la escritura la hace el job acotado (propicks_radar_job), nunca
una petición de lectura. Datos públicos de precio por empresa; el filtro
"fuera de cartera y watchlist" usa los símbolos del tenant firmado.

Cada fila separa el mes CONFIRMADO del mes EN FORMACIÓN, con fecha, precio,
fuente y versión de fórmula. Las empresas con evaluación inválida no son
oportunidades: cuentan en ``coverage``, no en los items. Una señal con
barrido o cierre fuera de la ventana vigente tampoco se publica: cuenta en
``coverage.stale``. La cobertura es global: no cambia con los filtros de la
lista (el tamaño filtrado está en ``total``).
"""

from __future__ import annotations

import logging
import math
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.tenancy import tenant_filters
from app.models import Company, Position, WatchItem
from app.services.propicks_dca_radar import (
    PAGE_SIZE,
    extreme_drawdown,
    implausible_adjusted_price,
    is_penny_stock,
    page_candidates,
    radar_day,
    summarize_quality_reasons,
)
from app.services.propicks_radar_job import universe_company_ids
from app.services.propicks_radar_quality import quality_for_companies
from app.services.propicks_radar_store import latest_public_signals

logger = logging.getLogger(__name__)

router = APIRouter()


def _tracked_symbols(db: Session) -> set[str]:
    watched = db.scalars(select(WatchItem.symbol).where(*tenant_filters(db, WatchItem))).all()
    held = db.scalars(
        select(Company.ticker)
        .join(Position, Position.company_id == Company.id)
        .where(Position.quantity > 0, *tenant_filters(db, Position))
    ).all()
    return {str(s).upper() for s in (*watched, *held)}


def _resolve_fair_values(db: Session, companies: list[Company]) -> dict:
    # Import diferido: el resolver de valor justo es pesado y el radar debe
    # seguir respondiendo (sin margen) si esa lectura falla.
    from app.services.fair_value_service import resolve_fair_values

    return resolve_fair_values(db, companies)


def _build_contribution_split(db: Session) -> dict:
    from app.services.plan_contribution_split import build_contribution_split

    return build_contribution_split(db)


def _decimal_or_none(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _overlay_margin(
    db: Session, items: list[dict], *, as_of: date,
) -> None:
    """Margen de seguridad canónico ``(V - P) / V`` solo para la página visible.

    Antes la oportunidad DCA no traía margen en ninguna fila (0 con margen):
    la valoración nunca se cableó al radar. Misma banda 0,2x-5x que el
    screener/ficha: fuera de ella el dato falta (null), nunca se recorta ni
    se pinta un 0. Sin valor justo o sin precio comparable, null honesto.
    """
    for item in items:
        item["margin_of_safety"] = None
        item["margin_as_of"] = None
    if not items:
        return
    try:
        with db.begin_nested():
            ids = [row["_company_id"] for row in items]
            companies = {
                c.id: c for c in db.scalars(select(Company).where(Company.id.in_(ids)))
            }
            readings = _resolve_fair_values(db, [companies[cid] for cid in ids if cid in companies])
    except Exception:  # noqa: BLE001 - sin margen antes que sin radar
        logger.warning("radar: margen de seguridad no disponible", exc_info=True)
        return
    from app.services.price_units import price_in_currency
    from app.valuation.currency import listing_currency

    for item in items:
        company = companies.get(item["_company_id"])
        reading = readings.get(item["_company_id"]) or {}
        # La fecha de la valoración no se puede deducir de la cotización.
        valuation_day = radar_day(reading.get("as_of"), through=as_of)
        if valuation_day is None:
            continue
        fair = _decimal_or_none(reading.get("value"))
        close = _decimal_or_none(item.get("close"))
        if company is None or fair is None or fair <= 0 or close is None or close <= 0:
            continue
        target_ccy = reading.get("currency") or listing_currency(company.ticker, company.currency)
        price = price_in_currency(
            close, quote_currency=item.get("currency"),
            target_currency=str(target_ccy), company=company,
        )
        if price is None or price <= 0:
            continue
        if not Decimal("0.2") <= fair / price <= Decimal("5"):
            continue
        item["margin_of_safety"] = float((fair - price) / fair)
        item["margin_as_of"] = valuation_day.isoformat()


def _overlay_suggested(db: Session, items: list[dict]) -> None:
    """Importe sugerido este mes según el reparto del plan (nivel DCA²).

    Solo las filas que el plan financia de verdad llevan importe; el resto
    va a null. Antes no había importe cableado y la lectura era «0,00 €
    sugerido en todas»: un cero inventado para valores fuera del plan (o en
    recorte/concentración) es peor que la ausencia declarada.
    """
    for item in items:
        item["suggested_amount"] = None
        item["suggested_currency"] = None
    if not items:
        return
    try:
        with db.begin_nested():
            split = _build_contribution_split(db)
    except Exception:  # noqa: BLE001 - sin sugerido antes que sin radar
        logger.warning("radar: reparto del plan no disponible", exc_info=True)
        return
    if not split.get("plan_exists"):
        return
    amounts = {}
    for row in split.get("allocations") or []:
        amount = row.get("amount")
        if isinstance(amount, (int, float)) and math.isfinite(amount) and amount > 0:
            amounts[str(row.get("ticker") or "").upper()] = float(amount)
    currency = split.get("currency")
    for item in items:
        if item.get("extreme_drawdown"):
            # Caída extrema: ningún importe sugerido la presenta como
            # aportación ordinaria; primero hay que entender el desplome.
            continue
        amount = amounts.get(str(item.get("ticker") or "").upper())
        if amount is not None:
            item["suggested_amount"] = amount
            item["suggested_currency"] = currency


@router.post("/radar/scan", status_code=202)
def enqueue_radar_scan(db: Session = Depends(get_db)) -> dict:
    """Encola un lote del barrido (ops/sync manual; el diario lo da el scheduler).

    El job es resumible por cursor: reintentar no duplica snapshots del día.
    """
    from app.workers.dramatiq_app import propicks_radar_scan

    tenant_id = db.info.get("tenant_id")
    user_id = db.info.get("user_id")
    # MEDIDO: el actor exige tenant_id y user_id (sesion de tenant); encolar
    # sin ellos crea un mensaje que siempre muere en el worker. Mejor 400 aqui.
    if tenant_id is None or not user_id:
        raise HTTPException(
            status_code=400,
            detail="El barrido manual exige contexto de tenant firmado.",
        )
    message = propicks_radar_scan.send(tenant_id=tenant_id, user_id=user_id)
    return {"status": "queued", "broker_message_id": str(message.message_id)}


@router.get("/radar/opportunities")
def list_radar_opportunities(
    page: int = Query(default=1, ge=1),
    level: int | None = Query(default=None),
    sector: str | None = Query(default=None),
    outside_tracked: bool = Query(default=False),
    quality: str | None = Query(default=None, pattern="^(clear)$"),
    auto_relax_quality: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=80),
    db: Session = Depends(get_db),
) -> dict:
    as_of = date.today()
    signals = latest_public_signals(db, as_of=as_of)
    company_ids = [s["company_id"] for s in signals]
    companies = {
        c.id: c
        for c in db.execute(
            select(Company.id, Company.ticker, Company.name, Company.sector, Company.currency)
            .where(Company.id.in_(company_ids))
        )
    } if company_ids else {}

    rows: list[dict] = []
    invalid = 0
    stale = 0
    implausible = 0
    for signal in signals:
        company = companies.get(signal["company_id"])
        if company is None:
            # Cuenta como inválida: ok+invalid+stale+implausible debe sumar
            # evaluated; sin esto la cobertura no cuadraba.
            invalid += 1
            continue
        payload = signal["payload"]
        # Caducada en el barrido (evaluate_candidate: invalid/reason=stale)
        # y caducada al leer (snapshot_at: status=stale) son la misma
        # causa: contar la primera como inválida inflaba invalid, dejaba
        # stale a cero y la vista explicaba mal el vacío.
        if payload["status"] == "stale" or payload.get("reason") == "stale":
            stale += 1
            continue
        if payload["status"] != "ok":
            invalid += 1
            continue
        current = payload.get("current") or {}
        # Nivel ausente/corrupto: no es una oportunidad listable y, si se
        # listaba, counts_by_level no sumaba el total (faltaban filas en
        # la distribución). Cuenta como inválida, como el resto de
        # señales no publicables.
        if type(current.get("level")) is not int or current["level"] not in (-2, -1, 1, 2, 3, 4):
            invalid += 1
            continue
        confirmed = payload.get("confirmed") or {}
        zone = current.get("zone") or {}
        metrics = current.get("metrics") or {}
        rows.append({
            "_company_id": signal["company_id"],
            "ticker": company.ticker,
            "name": company.name,
            "sector": company.sector,
            "currency": company.currency,
            "level": current.get("level"),
            "level_label": zone.get("label"),
            "status": current.get("status"),
            "signal_date": current.get("signal_date"),
            "close": current.get("close"),
            "price_date": payload.get("price_date"),
            "source": payload.get("source"),
            "price_verified": payload.get("price_verified"),
            "confirmed_level": confirmed.get("level"),
            "confirmed_period": confirmed.get("period"),
            "clear_price_signal": payload.get("clear_price_signal"),
            # Profundidad de la caída (las dos familias de la fórmula): es lo
            # que discrimina dentro de un nivel saturado y ordena la lista.
            "drawdown": metrics.get("drawdown"),
            "sma_gap": metrics.get("sma_gap"),
            "change": signal["change"],
            "formula_version": payload.get("formula_version"),
            "scan_date": signal["scan_date"],
            "quality": None,
        })
        # Extrema verificada (>=80 %): marcada para la vista; el orden ya
        # la pone detrás de las ordinarias y no lleva importe sugerido.
        rows[-1]["extreme_drawdown"] = extreme_drawdown(rows[-1])

    # Puerta de precio ajustado plausible, siempre activa: una caída
    # >=95% desde el máximo (99-100% en producción) encabezaba el ranking
    # por profundidad con ajustes dudosos, y una del 90-95% sin precio
    # verificado tampoco es una oportunidad defendible. Se excluyen y se
    # cuentan, también cuando el usuario desmarca calidad.
    plausible_rows = [r for r in rows if not implausible_adjusted_price(r)]
    implausible = len(rows) - len(plausible_rows)
    # Penny stocks (cierre < 5 en su divisa, 500 en subunidad): tampoco
    # son oportunidad DCA aunque el usuario apague calidad. Se cuentan
    # aparte para que la cobertura cuadre:
    # ok+invalid+stale+implausible+penny = evaluated.
    rows = [r for r in plausible_rows if not is_penny_stock(r)]
    penny = len(plausible_rows) - len(rows)

    # Cobertura GLOBAL del universo: se calcula antes de los filtros y no
    # cambia con ellos (el tamaño filtrado está en ``total``).
    universe_ids = set(universe_company_ids(db))
    universe = len(universe_ids)
    evaluated_in_universe = sum(1 for s_ in signals if s_["company_id"] in universe_ids)
    coverage = {
        "universe": universe,
        "evaluated": len(signals),
        # Partición exacta del universo: evaluadas que siguen en el
        # universo + sin evaluar = universo. Las señales de empresas que
        # ya no están en el universo se cuentan aparte; sin estos dos
        # cajones, «1.000 en el universo» y las evaluadas no cuadraban.
        "not_evaluated": universe - evaluated_in_universe,
        "outside_universe": len(signals) - evaluated_in_universe,
        "ok": len(rows),
        "invalid": invalid,
        "stale": stale,
        "implausible": implausible,
        "penny": penny,
        # Hueco fechado: con 0 vigentes hay que poder decir de cuándo es
        # el último barrido/cierre, no solo cuántas caducaron.
        "latest_scan_date": max((s["scan_date"] for s in signals), default=None),
        # Solo fechas de mercado canónicas y no futuras: un payload
        # corrupto no puede fechar la frescura con un día inventado.
        "latest_price_date": max(
            (day.isoformat() for s in signals
             if (day := radar_day(s.get("price_date"), through=as_of)) is not None),
            default=None,
        ),
    }

    sectors = sorted({r["sector"] for r in rows if r["sector"]})
    if q and q.strip():
        # Buscador por ticker o nombre sobre las vigentes: sin él, encontrar
        # una empresa entre ~785 era paginar a ciegas de 20 en 20. Se aplica
        # antes de calidad/nivel para que total y counts_by_level cuadren
        # con lo listado; la cobertura sigue siendo global.
        needle = q.strip().casefold()
        rows = [r for r in rows
                if needle in str(r["ticker"] or "").casefold()
                or needle in str(r["name"] or "").casefold()]
    # Conteo por paso de filtro: cada paso resta lo suyo y la cadena
    # cuadra (vigentes -> sector -> calidad -> fuera de cartera -> nivel).
    filter_counts: dict[str, int | None] = {
        "current": len(rows), "after_sector": None, "after_quality": None,
        "after_outside_tracked": None, "total": None,
    }
    if sector:
        # Sin distinción de mayúsculas/espacios: un sector tecleado en la
        # URL («technology») dejaba la lista vacía pese a haber candidatos
        # del sector, y el vacío se atribuía a los filtros en general.
        wanted = sector.strip().casefold()
        rows = [r for r in rows if (r["sector"] or "").strip().casefold() == wanted]
    filter_counts["after_sector"] = len(rows)
    # Overlay de calidad (datos de tenant, solo en lectura; NUNCA entra en
    # los snapshots públicos). Es la parte cara de la lectura (fundamentales,
    # liquidez y métricas por empresa): calcularlo para todo el barrido
    # (~1.000 empresas) dejaba /dca esperando hasta agotar el presupuesto
    # del cliente. Sin filtro de calidad solo se calcula para la página
    # visible (20 filas); con ``quality=clear`` hace falta para decidir el
    # filtro, y se acota a las filas ya filtradas por sector.
    quality_excluded: int | None = None
    # Denominador honesto de las excluidas por calidad: filas que llegaron
    # a ese filtro (tras buscador/sector), no las vigentes globales. Con un
    # sector activo, «X de las 785 vigentes» no cuadraba con X contado solo
    # dentro del sector.
    quality_base: int | None = None
    quality_fallback = False
    quality_summary: dict | None = None
    auto_relaxed_quality_count: int | None = None
    if quality == "clear":
        verdicts = quality_for_companies(db, [r["_company_id"] for r in rows], as_of=as_of)
        for row in rows:
            row["quality"] = verdicts.get(row["_company_id"])
        before_quality = len(rows)
        quality_base = before_quality
        # Desglose por motivo: «todas fuera por calidad» sin decir si es
        # liquidez, FCF, capitalización o dato ausente no explica nada.
        quality_summary = summarize_quality_reasons([r["quality"] for r in rows])
        passed_rows = [r for r in rows if (r["quality"] or {}).get("passed")]
        quality_excluded = before_quality - len(passed_rows)
        # Solo el cliente que declara una preferencia implícita puede
        # relajarla; se entregan los conteos de la lectura SIN ese filtro.
        if auto_relax_quality is True and before_quality > 0 and not passed_rows:
            auto_relaxed_quality_count = quality_excluded
            quality_excluded = quality_base = quality_summary = None
        else:
            rows = passed_rows
    filter_counts["after_quality"] = len(rows) if quality == "clear" and auto_relaxed_quality_count is None else None
    tracked = _tracked_symbols(db) if outside_tracked else None
    counts_by_level: dict[str, int] = {}
    eligible_rows = [r for r in rows if tracked is None or r["ticker"].upper() not in tracked]
    for row in eligible_rows:
        # Solo niveles de zona reales: un nivel ausente/corrupto contaba
        # como clave "None" y la distribución no sumaba el total listado.
        if type(row["level"]) is int and row["level"] in (-2, -1, 1, 2, 3, 4):
            key = str(row["level"])
            counts_by_level[key] = counts_by_level.get(key, 0) + 1
    filter_counts["after_outside_tracked"] = len(eligible_rows) if tracked is not None else None
    paged = page_candidates(rows, page=page, level=level, outside_tracked=tracked)
    filter_counts["total"] = paged["total"]
    if quality != "clear":
        verdicts = quality_for_companies(
            db, [r["_company_id"] for r in paged["items"]], as_of=as_of)
        for row in paged["items"]:
            row["quality"] = verdicts.get(row["_company_id"])
    # Margen de seguridad e importe sugerido del plan: overlays de la página
    # visible (20 filas), como calidad. Degradan a null, nunca rompen el radar.
    _overlay_margin(db, paged["items"], as_of=as_of)
    _overlay_suggested(db, paged["items"])
    for row in paged["items"]:
        row.pop("_company_id", None)

    return {
        "as_of": as_of.isoformat(),
        "page": paged["page"],
        "page_size": PAGE_SIZE,
        "total": paged["total"],
        "has_more": paged["has_more"],
        "items": paged["items"],
        "counts_by_level": counts_by_level,
        "sectors": sectors,
        "coverage": coverage,
        # Excluidas por los filtros por defecto, contadas para explicarlo
        # en la vista: calidad/liquidez (solo si se pidió el filtro, que la
        # vista activa por defecto) y precio ajustado no plausible.
        "excluded": {"quality": quality_excluded, "quality_base": quality_base,
                     "implausible": implausible,
                     "penny": penny,
                     "quality_fallback": quality_fallback,
                     # evaluated/passed/excluded forman partición; by_reason
                     # cuenta empresas por motivo (puede sumar más).
                     "quality_summary": quality_summary},
        "filter_counts": filter_counts,
        **({"auto_relaxed_quality_count": auto_relaxed_quality_count}
           if auto_relaxed_quality_count is not None else {}),
    }
