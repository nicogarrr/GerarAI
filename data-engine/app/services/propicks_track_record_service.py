"""Track record vivo de ProPicks ("Selecciones anteriores") desde propick_snapshots.

El historial incluye TODAS las selecciones del embudo, no solo las
ganadoras: un pick con retorno negativo sigue en la tabla y cuenta igual
que uno positivo. No hay filtro de ganadores en ningun lado de este
servicio (ni en el endpoint ni en el chat): el titulo honesto es
"Selecciones anteriores", no "Ganadores anteriores".

Reglas de rotulado honesto (nada inventado, cada cifra con fuente y fecha):
- Entrada = mes del snapshot; precio de entrada = el congelado en el payload
  con la fecha en que se guardo.
- Precio actual = ultimo cierre en market_prices con su fecha; si tiene mas
  de 7 dias se reporta como sin dato actual (current_stale=true), nunca se
  muestra un precio viejo como si fuera el de hoy.
- Salida = el ticker deja de estar en el snapshot del mes siguiente; precio
  de salida = ultimo cierre persistido a fecha del as_of de ese snapshot.
- Columna fija de 90 dias desde la fecha del precio de entrada.
- Rentabilidades del pick con adj_close (entrada y final) cuando existe,
  como la de SPY; un split no se lee como caida. Sin adj_close: cierre vs
  precio congelado.
- vs SPY = serie diaria ingerida de Yahoo en benchmark_prices (job diario);
  si aun no hay filas, se usa la descarga directa con cache y se etiqueta la
  fuente; si tampoco hay, los campos vs SPY salen null.
- Sin agregado anual ni compuesto: con menos de 12 snapshots solo se expone
  "N meses de historial".
"""
from __future__ import annotations

import copy
import time
from bisect import bisect_right
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from statistics import mean, median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice
from app.models.benchmark_price import BenchmarkPrice
from app.models.propick_snapshot import PropickSnapshot

SPY_SYMBOL = "SPY"
STALE_DAYS = 7
HORIZON_DAYS = 90
# Un cruce "a fecha de" acepta el ultimo cierre dentro de esta ventana; mas
# alla seria vender un precio de otro momento como el de esa fecha.
MATCH_TOLERANCE_DAYS = 10

# Modelo de costes DECLARADO (sensibilidad, no una tarifa de broker): ida y
# vuelta en bps sobre el nocional. La cifra principal sigue siendo bruta; la
# neta estimada existe para que "sin costes" no se lea como "coste cero".
# No-USD incluye un colchon de conversion FX.
#
# Comparabilidad de divisa (orden 2026-12-12): SPY va en USD, asi que el
# retorno que se compara con SPY va convertido a USD con el FX fechado de
# entrada y de salida de CADA pick (fx_rates, point-in-time <= fecha, max
# FX_MAX_AGE_DAYS). Sin FX fechado en alguna de las dos fechas el pick NO
# entra en ninguna afirmacion vs SPY (ni exceso, ni % que bate): se cuenta
# aparte como missing_fx. Una advertencia no basta para publicar un numero
# no comparable.
COST_MODEL_VERSION = "costs-v1-assumed"
COST_ROUND_TRIP_BPS_USD = 30.0
COST_ROUND_TRIP_BPS_NON_USD = 80.0
COST_ROUND_TRIP_BPS_BENCHMARK = 5.0
TOP_N_ACCOUNTABILITY = 20
FX_MAX_AGE_DAYS = 10
# Suelo de evidencia para hablar de comportamiento (medicion A21): con
# menos de 12 cohortes mensuales medidas a 90 dias, la mediana y el % que
# bate a SPY son descripcion de una muestra corta, no una afirmacion.
MIN_COHORTS_FOR_CLAIM = 12
# Entrada ejecutable: un precio de entrada de mas de 7 dias antes del
# congelado incluye movimiento anterior a la seleccion; ese pick no sostiene
# la afirmacion a 90 dias (se cuenta aparte, no se excluye en silencio).
MAX_ENTRY_PRICE_AGE_DAYS = STALE_DAYS
COMPARISON_CURRENCY = "USD"
# Caché fechada de la lectura completa: reconstruir 855 selecciones en cada
# carga (y dos veces si el cliente reintentaba tras el timeout en frío)
# saturaba el motor. 15 min acota la vejez de precios/FX/SPY, el payload
# lleva generated_at para que la UI la feche, y la huella de snapshots
# invalida al instante cuando se congela un mes nuevo.
TRACK_RECORD_CACHE_TTL_SECONDS = 900.0
_track_record_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}


def _net_est(pct: float | None, round_trip_bps: float) -> float | None:
    if pct is None:
        return None
    return (1.0 + pct) * (1.0 - round_trip_bps / 10_000.0) - 1.0


def _resolve_currency(pick: dict, company) -> tuple[str | None, str]:
    """Divisa de cotizacion de la fila y su fuente, sin inventarla.

    Orden: la congelada en el snapshot (normalizada: «usd» en minusculas
    dejaba el precio en N/D en la vista, que exige codigo ISO), la de la
    ficha de la empresa y la unidad inequivoca del sufijo del listado
    (.L -> GBX peniques, .MC -> EUR...). Sin ninguna de las tres queda
    sin declarar y el precio va en N/D contado, no con una divisa supuesta.
    """
    from app.valuation.currency import (
        SUFFIX_QUOTE_UNIT,
        _ticker_suffix,
        canonical_currency_code,
        is_currency_code,
    )

    for raw, source in ((pick.get("currency"), "snapshot"),
                        (getattr(company, "currency", None), "company")):
        text = str(raw or "").strip()
        if text and is_currency_code(text):
            return canonical_currency_code(text), source
    suffix = _ticker_suffix(str(pick.get("ticker") or ""))
    if suffix and suffix in SUFFIX_QUOTE_UNIT:
        return SUFFIX_QUOTE_UNIT[suffix], "listing_suffix"
    return None, "undeclared"


def track_record_summary(payload: dict[str, Any]) -> dict[str, Any]:
    """Resumen ligero para junto a la recomendacion, sin las 855 filas.

    La recomendacion de hoy debe llevar al lado si hay historial vencido
    que la respalde: medidos/maduros a 90 dias y el primer vencimiento.
    """
    summary = payload.get("summary_90d") or {}
    return {
        "generated_at": payload.get("generated_at"),
        "snapshots_count": payload.get("snapshots_count", 0),
        "horizon_days": payload.get("horizon_days", HORIZON_DAYS),
        "counts": payload.get("counts"),
        "summary_90d": summary,
        "first_horizon_date": summary.get("first_horizon_date"),
        "next_horizon_date": summary.get("next_horizon_date"),
        "has_matured_history": bool(summary.get("picks_measured_90d")),
    }


def _cost_bps(currency: str | None) -> float:
    return COST_ROUND_TRIP_BPS_USD if (currency or "").upper() == "USD" else COST_ROUND_TRIP_BPS_NON_USD


def _summary_90d(rows: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """Agregado honesto a 90 dias en USD: denominadores siempre visibles.

    picks_matured = horizonte cumplido; picks_measured = con retorno EN USD
    (convertido con FX fechado entrada/salida) y SPY: solo esos sostienen
    exceso y % que bate a SPY. Un pick maduro con retorno local y SPY pero
    sin FX fechado es picks_missing_fx (no comparable, no se afirma nada);
    el resto de maduros sin medir es outcome ausente. Ninguno se excluye en
    silencio. Las cohortes mensuales se solapan (mismo ticker en meses
    seguidos): N no son observaciones independientes, se expone
    distinct_tickers_measured junto al N.
    """
    matured = [r for r in rows if r["horizon_date"] and date.fromisoformat(r["horizon_date"]) <= today]
    stale_entry = [
        r for r in matured
        if r.get("entry_price_age_days") is not None
        and r["entry_price_age_days"] > MAX_ENTRY_PRICE_AGE_DAYS
        and r.get("pct_90d_usd") is not None and r["spy_pct_90d"] is not None
    ]
    stale_ids = {id(r) for r in stale_entry}
    measured = [
        r for r in matured
        if r.get("pct_90d_usd") is not None and r["spy_pct_90d"] is not None
        and id(r) not in stale_ids
    ]
    missing_fx = [
        r for r in matured
        if r["pct_90d"] is not None and r["spy_pct_90d"] is not None and r.get("pct_90d_usd") is None
    ]
    cohorts_matured = len({r["entry_month"] for r in matured})
    cohorts_measured = len({r["entry_month"] for r in measured})
    excess = [r["pct_90d_usd"] - r["spy_pct_90d"] for r in measured]
    excess_net = [
        r["pct_90d_net_est"] - r["spy_pct_90d_net_est"]
        for r in measured
        if r["pct_90d_net_est"] is not None and r["spy_pct_90d_net_est"] is not None
    ]
    net_values = [r["pct_90d_net_est"] for r in measured if r["pct_90d_net_est"] is not None]
    return {
        "currency": COMPARISON_CURRENCY,
        "picks_total": len(rows),
        "picks_matured_90d": len(matured),
        "picks_pending_90d": len(rows) - len(matured),
        # Primer vencimiento del horizonte y proximo por vencer: sin
        # historial vencido hay que poder decir desde cuando lo habra
        # (p. ej. primer 90d el 24 dic), no solo que aun no hay datos.
        "first_horizon_date": min(
            (r["horizon_date"] for r in rows if r["horizon_date"]), default=None),
        "next_horizon_date": min(
            (r["horizon_date"] for r in rows
             if r["horizon_date"] and date.fromisoformat(r["horizon_date"]) > today),
            default=None),
        "picks_measured_90d": len(measured),
        "picks_missing_fx_90d": len(missing_fx),
        "picks_stale_entry_90d": len(stale_entry),
        "picks_missing_outcome_90d": (
            len(matured) - len(measured) - len(missing_fx) - len(stale_entry)
        ),
        "cohorts_matured_90d": cohorts_matured,
        "cohorts_measured_90d": cohorts_measured,
        "min_cohorts_for_claim": MIN_COHORTS_FOR_CLAIM,
        "evidence_status": (
            "no_matured_measured" if not measured
            else "insufficient_sample" if cohorts_measured < MIN_COHORTS_FOR_CLAIM
            else "descriptive_history"
        ),
        "distinct_tickers_measured_90d": len({r["ticker"] for r in measured}),
        "median_pct_90d": median([r["pct_90d_usd"] for r in measured]) if measured else None,
        "mean_pct_90d": mean([r["pct_90d_usd"] for r in measured]) if measured else None,
        "median_spy_pct_90d": median([r["spy_pct_90d"] for r in measured]) if measured else None,
        "median_excess_vs_spy_90d": median(excess) if excess else None,
        "share_beating_spy_90d": (sum(1 for e in excess if e > 0) / len(excess)) if excess else None,
        "share_negative_90d": (
            sum(1 for r in measured if r["pct_90d_usd"] < 0) / len(measured)
        ) if measured else None,
        "median_pct_90d_net_est": median(net_values) if net_values else None,
        "median_excess_vs_spy_90d_net_est": median(excess_net) if excess_net else None,
    }


def _fx_leg(table, *, base: str, quote: str, as_of: date):
    """(base por 1 quote, rate_date) point-in-time o None; max FX_MAX_AGE_DAYS."""
    from app.services.portfolio_fx_service import PortfolioFXService

    point = PortfolioFXService.latest_point_from_table(
        table, base=base, quote=quote, as_of=as_of, max_age_days=FX_MAX_AGE_DAYS
    )
    if point is None:
        return None
    rate_date, rate, inverted = point
    return (Decimal(1) / rate if inverted else rate), rate_date


def _usd_per_unit(table, currency: str | None, as_of: date):
    """USD por 1 unidad de `currency` en `as_of` (FX fechado) o None.

    Directo contra USD o cruce por EUR (la convencion guardada del BCE es
    base EUR); subunidades (GBp) dividen por su divisor. Divisa ausente o
    desconocida = None: no comparable, nunca se adivina 1.
    Devuelve (rate, [rate_dates usados]).
    """
    from app.valuation.currency import normalize_currency

    major, divisor = normalize_currency(currency)
    if major is None:
        return None
    factor = Decimal(1) / Decimal(divisor)
    if major == COMPARISON_CURRENCY:
        return factor, []
    direct = _fx_leg(table, base=COMPARISON_CURRENCY, quote=major, as_of=as_of)
    if direct is not None:
        return direct[0] * factor, [direct[1]]
    leg_in = _fx_leg(table, base="EUR", quote=major, as_of=as_of) if major != "EUR" else None
    leg_out = _fx_leg(table, base=COMPARISON_CURRENCY, quote="EUR", as_of=as_of)
    if leg_out is None:
        return None
    if major == "EUR":
        return leg_out[0] * factor, [leg_out[1]]
    if leg_in is None:
        return None
    return leg_in[0] * leg_out[0] * factor, [leg_in[1], leg_out[1]]


def _pct_usd(table, currency, pct_local, entry_date, end_date):
    """Retorno local -> USD con FX de entrada y salida. (pct_usd, fx_info)."""
    if pct_local is None or entry_date is None or end_date is None:
        return None, None
    fx_entry = _usd_per_unit(table, currency, entry_date)
    fx_end = _usd_per_unit(table, currency, end_date)
    if fx_entry is None or fx_end is None or fx_entry[0] <= 0:
        return None, None
    # Decimal: con float, un empate exacto con SPY (FX sin cambio) salia
    # 0,020000000000000018 > 0,02 y contaba como "bate" sin batir.
    pct_usd = float((Decimal(1) + Decimal(str(pct_local))) * (fx_end[0] / fx_entry[0]) - 1)
    info = {
        "usd_per_unit_entry": float(fx_entry[0]),
        "usd_per_unit_exit": float(fx_end[0]),
        "fx_rate_dates_entry": [d.isoformat() for d in fx_entry[1]],
        "fx_rate_dates_exit": [d.isoformat() for d in fx_end[1]],
        "fx_max_age_days": FX_MAX_AGE_DAYS,
    }
    return pct_usd, info


def _benchmark_block() -> dict[str, Any]:
    return {
        "symbol": SPY_SYMBOL,
        "currency": COMPARISON_CURRENCY,
        "comparison_currency": COMPARISON_CURRENCY,
        "fx_applied": True,
        "fx_basis": (
            "retorno del pick convertido a USD con FX fechado de entrada y salida "
            f"(fx_rates point-in-time, max {FX_MAX_AGE_DAYS} dias); sin FX fechado "
            "el pick no se compara con SPY"
        ),
    }


def ingest_spy_prices(
    db: Session,
    *,
    period: str = "1y",
    fetcher: Callable[..., dict[str, list[Any]]] | None = None,
) -> dict[str, Any]:
    """Ingesta diaria de SPY (Yahoo, gratis) en benchmark_prices.

    Upsert por (symbol, date); devuelve barras escritas. La fuente queda
    registrada en cada fila.
    """
    if fetcher is None:
        from app.services.propicks_price_service import fetch_history_yfinance

        fetcher = fetch_history_yfinance
    history = fetcher([SPY_SYMBOL], period=period)
    bars = list(history.get(SPY_SYMBOL) or [])
    written = 0
    # Una sola lectura por tanda: la clave (symbol, date) es unica y la
    # lista de dias acota la query (sin historial que hidratar de mas).
    days = {bar.day for bar in bars}
    existing_by_day: dict[date, BenchmarkPrice] = {}
    if days:
        existing_by_day = {
            row.date: row
            for row in db.scalars(
                select(BenchmarkPrice).where(
                    BenchmarkPrice.symbol == SPY_SYMBOL,
                    BenchmarkPrice.date.in_(days),
                )
            )
        }
    for bar in bars:
        existing = existing_by_day.get(bar.day)
        if existing is not None:
            # Mismo valor: no se reescribe la fila (ni su updated_at).
            if (
                existing.close != bar.close
                or existing.adj_close != bar.adj_close
                or existing.source != "yfinance"
            ):
                existing.close = bar.close
                existing.adj_close = bar.adj_close
                existing.source = "yfinance"
        else:
            existing = BenchmarkPrice(
                symbol=SPY_SYMBOL,
                date=bar.day,
                close=bar.close,
                adj_close=bar.adj_close,
                source="yfinance",
            )
            db.add(existing)
            # Un dia duplicado en la misma tanda actualiza el pendiente,
            # como hacia el SELECT por barra con autoflush.
            existing_by_day[bar.day] = existing
        written += 1
    db.commit()
    latest = db.scalar(
        select(BenchmarkPrice.date)
        .where(BenchmarkPrice.symbol == SPY_SYMBOL)
        .order_by(BenchmarkPrice.date.desc())
        .limit(1)
    )
    return {
        "status": "ok" if bars else "empty",
        "symbol": SPY_SYMBOL,
        "bars_written": written,
        "latest_date": latest.isoformat() if latest else None,
    }


def _spy_series(
    db: Session, cutoff: date, *, allow_live: bool = True
) -> tuple[list[tuple[date, Decimal]], str]:
    """Serie SPY (fecha, precio) ascendente y su fuente.

    Preferimos la serie ingerida (adj_close si existe, close si no); si no
    hay filas, la descarga directa de Yahoo ya ajustada (cache de 6h); si ni
    una ni otra, lista vacia y los campos vs SPY salen null. Con
    ``allow_live=False`` (chat) nunca se sale a la red: solo la serie ingerida.
    """
    rows = db.scalars(
        select(BenchmarkPrice)
        .where(BenchmarkPrice.symbol == SPY_SYMBOL, BenchmarkPrice.date >= cutoff)
        .order_by(BenchmarkPrice.date)
    ).all()
    series = [
        (r.date, Decimal(str(r.adj_close if r.adj_close is not None else r.close)))
        for r in rows
        if (r.adj_close is not None and r.adj_close > 0) or (r.close is not None and r.close > 0)
    ]
    if series:
        return series, "yahoo (ingerido)"
    if not allow_live:
        return [], "sin_datos"
    try:
        from app.services.portfolio_intelligence_service import _live_benchmark_prices

        live = _live_benchmark_prices(cutoff)
    except Exception:
        live = None
    if not live:
        return [], "sin_datos"
    return [(r.date, Decimal(str(r.adj_close))) for r in live if r.adj_close], "yahoo (directo)"


def _price_at_or_before(
    series: list[tuple[date, Decimal]], target: date, *, tolerance_days: int = MATCH_TOLERANCE_DAYS
) -> tuple[date, Decimal] | None:
    """Ultimo punto de la serie en target o antes, dentro de la tolerancia."""
    if not series:
        return None
    idx = bisect_right([d for d, _ in series], target) - 1
    if idx < 0:
        return None
    day, price = series[idx]
    if (target - day).days > tolerance_days:
        return None
    return day, price


def _latest_price(db: Session, company_id: int) -> MarketPrice | None:
    return db.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company_id, MarketPrice.close.isnot(None))
        .order_by(MarketPrice.date.desc())
        .limit(1)
    )


class _PricePoint:
    """Fila de market_prices precargada (close/adj_close/date), misma lectura
    que el ORM para los consumidores de abajo."""

    __slots__ = ("date", "close", "adj_close")

    def __init__(self, day: date, close, adj_close) -> None:
        self.date = day
        self.close = close
        self.adj_close = adj_close


def _preload_prices(
    db: Session, company_ids: list[int], min_target: date
) -> dict[int, list[_PricePoint]]:
    """Un SELECT para todos los cierres que el track record puede necesitar.

    Sustituye los ~5 SELECTs por pick (entrada/salida/horizonte/actual).
    Cota inferior: el candidato de ``_price_at`` mas viejo que aun pasa la
    tolerancia (target - MATCH_TOLERANCE_DAYS). Lo mas antiguo fuera de la
    ventana nunca era elegible (tolerancia) salvo en ``_latest_price``: esa
    compañia sin filas en ventana cae en el fallback SQL de ``_series_latest``,
    que conserva el comportamiento exacto.
    """
    lower = min_target - timedelta(days=MATCH_TOLERANCE_DAYS)
    rows = db.execute(
        select(
            MarketPrice.company_id,
            MarketPrice.date,
            MarketPrice.close,
            MarketPrice.adj_close,
        )
        .where(
            MarketPrice.company_id.in_(company_ids),
            MarketPrice.close.isnot(None),
            MarketPrice.date >= lower,
        )
        .order_by(MarketPrice.company_id, MarketPrice.date)
    ).all()
    series: dict[int, list[_PricePoint]] = {}
    for company_id, day, close, adj_close in rows:
        series.setdefault(company_id, []).append(_PricePoint(day, close, adj_close))
    return series


def _series_price_at(points: list[_PricePoint], target: date) -> _PricePoint | None:
    """``_price_at`` en memoria: max fecha <= target, tolerancia identica."""
    idx = bisect_right([p.date for p in points], target) - 1
    if idx < 0:
        return None
    point = points[idx]
    if (target - point.date).days > MATCH_TOLERANCE_DAYS:
        return None
    return point


def _series_latest(
    db: Session, series: dict[int, list[_PricePoint]], company_id: int
) -> _PricePoint | MarketPrice | None:
    """``_latest_price`` en memoria; fallback SQL si la compañia no tiene
    cierres dentro de la ventana precargada (su ultimo cierre es mas viejo:
    mismo resultado que la consulta original, sin tolerancia)."""
    points = series.get(company_id)
    if points:
        return points[-1]
    return _latest_price(db, company_id)


def _price_at(db: Session, company_id: int, target: date) -> MarketPrice | None:
    row = db.scalar(
        select(MarketPrice)
        .where(
            MarketPrice.company_id == company_id,
            MarketPrice.close.isnot(None),
            MarketPrice.date <= target,
        )
        .order_by(MarketPrice.date.desc())
        .limit(1)
    )
    if row is not None and (target - row.date).days > MATCH_TOLERANCE_DAYS:
        return None
    return row


def _pct(end: Decimal | None, start: Decimal | None) -> float | None:
    if end is None or start is None or start <= 0:
        return None
    return float((end - start) / start)


def _pick_return(
    price_at,
    end_row,
    entry_price: Decimal | None,
    entry_price_date: date | None,
) -> float | None:
    """Rentabilidad del pick entre la entrada y ``end_row``.

    El precio de entrada congelado y ``close`` NO estan ajustados: un split
    entre ambas fechas (4:1 -> el cierre cae a la cuarta parte) se leia como
    una caida del 75 %. Si hay ``adj_close`` en la fecha de entrada y en la
    final, el precio congelado se lleva a la misma base ajustada con el factor
    de ajuste de su fecha (adj_close/close) y se compara con el ``adj_close``
    final: rentabilidad ajustada por splits y dividendos, la misma base que
    SPY. Se conserva el precio congelado como referencia (puede venir de otra
    hora o fuente que el cierre persistido). Sin adj_close en alguna de las
    dos fechas se mantiene el calculo anterior.
    """
    if (
        entry_price is not None
        and entry_price_date is not None
        and end_row.adj_close is not None
        and end_row.adj_close > 0
    ):
        entry_row = price_at(entry_price_date)
        if (
            entry_row is not None
            and entry_row.adj_close is not None
            and entry_row.adj_close > 0
            and entry_row.close is not None
            and entry_row.close > 0
        ):
            factor = Decimal(str(entry_row.adj_close)) / Decimal(str(entry_row.close))
            return _pct(Decimal(str(end_row.adj_close)), entry_price * factor)
    return _pct(Decimal(str(end_row.close)), entry_price)



# Avisos de medicion del track record (revision de lookahead, riesgos A-D). Texto fijo, sin cifras:
# declara lo que NO esta medido para que la tabla no se lea como validacion historica.
AVISOS_PIT = [
    "Solo hacia delante: cada selección se congela una vez al mes (el primer congelado del mes gana) "
    "y no se edita después.",
    "Histórico retroactivo: NO_MEDIDO (no PIT). No se reconstruye ningún periodo anterior: los "
    "fundamentales se fechan por cuándo los guardamos, no por su fecha de presentación.",
    "Entrada al último cierre guardado en el snapshot, sin retraso de ejecución. Rentabilidades brutas: "
    "sin costes ni impuestos.",
    "Incluye todas las selecciones del embudo, no solo las ganadoras: un pick "
    "con retorno negativo sigue en la tabla y cuenta igual que uno positivo.",
    "Comparación con SPY en USD: el retorno de cada pick se convierte a USD con el FX "
    "fechado de su entrada y su salida; sin FX fechado en alguna fecha no se compara "
    "con SPY (se cuenta aparte), porque un retorno en divisa local no es comparable.",
    "Muestra corta: con menos de 12 cohortes mensuales medidas a 90 días, la mediana y "
    "el porcentaje que bate a SPY describen esa muestra, no prueban comportamiento. "
    "Un precio de entrada de más de 7 días antes del congelado tampoco sostiene la "
    "cifra a 90 días (se cuenta aparte).",
]
# Misma lista para el chat en inglés (mismo orden, mismo contenido).
AVISOS_PIT_EN = [
    "Forward only: each selection is frozen once a month (the first freeze of the month wins) and is "
    "not edited afterwards.",
    "Retroactive history: NOT MEASURED (not point-in-time). No earlier period is reconstructed: "
    "fundamentals are dated by when we stored them, not by their filing date.",
    "Entry at the last close stored in the snapshot, with no execution delay. Gross returns: "
    "no costs or taxes.",
    "It lists every funnel pick, not just the winners: a pick with a negative "
    "return stays in the table and counts the same as a positive one.",
    "Comparison with SPY is in USD: each pick return is converted to USD with the dated "
    "FX at its entry and exit; without dated FX at either date it is not compared with "
    "SPY (counted separately), because a local-currency return is not comparable.",
    "Short sample: with fewer than 12 monthly cohorts measured at 90 days, the median "
    "and the share beating SPY describe that sample; they do not prove behaviour. "
    "An entry price more than 7 days before the freeze does not support the 90-day "
    "figure either (counted separately).",
]

def _exit_index(picks_by_month: list[dict[str, dict]], idx: int, ticker: str) -> int | None:
    """Primer snapshot posterior a `idx` en el que el ticker ya no esta, o None si sigue.

    Un pick que siguio en el mes siguiente pero salio despues no es «activo»: antes
    solo se miraba el snapshot siguiente, asi que la fila de su primer mes seguia
    marcada activa y comparada con el precio de hoy aunque ya hubiera salido.
    """
    for later in range(idx + 1, len(picks_by_month)):
        if ticker not in picks_by_month[later]:
            return later
    return None


def _cost_model() -> dict[str, Any]:
    return {
        "version": COST_MODEL_VERSION,
        "basis": "supuesto declarado de sensibilidad, no tarifa de broker; la cifra principal es bruta",
        "round_trip_bps_usd": COST_ROUND_TRIP_BPS_USD,
        "round_trip_bps_non_usd_incl_fx": COST_ROUND_TRIP_BPS_NON_USD,
        "round_trip_bps_benchmark": COST_ROUND_TRIP_BPS_BENCHMARK,
    }


def build_track_record(
    db: Session, *, today: date | None = None, allow_live_spy: bool = True
) -> dict[str, Any]:
    """Track record por pick a partir de los snapshots mensuales congelados."""
    today = today or date.today()
    generated_at = datetime.now(UTC).isoformat()
    snapshots = db.scalars(select(PropickSnapshot).order_by(PropickSnapshot.month)).all()
    if not snapshots:
        return {
            "generated_at": generated_at,
            "snapshots_count": 0,
            "history_label": "sin snapshots mensuales todavia",
            "history_scope": "all_picks",
            "months": [],
            "stale_threshold_days": STALE_DAYS,
            "horizon_days": HORIZON_DAYS,
            "spy": {"available": False, "source": "sin_datos", "latest_date": None},
            "picks": [],
            "counts": {"registered_picks": 0, "without_ticker": 0,
                       "duplicates_collapsed": 0, "table_rows": 0,
                       "passed_count_total": 0, "currency_undeclared_rows": 0},
            "cohorts": [],
            "summary_90d": _summary_90d([], today),
            "summary_90d_top20": _summary_90d([], today),
            "selection_scope": "all_funnel_passers_not_top_n",
            "benchmark": _benchmark_block(),
            "cost_model": _cost_model(),
            "avisos_pit": list(AVISOS_PIT),
        }

    months = [s.month for s in snapshots]
    # El payload se congela ordenado por score descendente: la posicion en
    # el array ES el rank ex ante (el campo rank se excluye al congelar).
    # Identidad estable: company_id congelado si existe (un renombrado de
    # ticker no rompe la serie ni marca una salida falsa); snapshots viejos
    # sin company_id caen al ticker, como hasta ahora.
    def _pick_key(p: dict) -> str:
        cid = p.get("company_id")
        return f"id:{cid}" if isinstance(cid, int) and cid > 0 else str(p["ticker"])

    # Conteos que cuadran: registradas en los snapshots = filas de la
    # tabla + sin ticker + duplicadas del mismo mes colapsadas. Sin estos
    # cajones, 780 registradas frente a 767 en tabla dejaban 13 sin
    # explicar y la vista los atribuia a duplicados sin saberlo.
    registered_picks = 0
    without_ticker = 0
    duplicates_collapsed = 0
    picks_by_month: list[dict[str, dict]] = []
    for s in snapshots:
        month_picks: dict[str, dict] = {}
        for i, p in enumerate(s.payload.get("picks") or []):
            registered_picks += 1
            if not p.get("ticker"):
                without_ticker += 1
                continue
            key = _pick_key(p)
            if key in month_picks:
                duplicates_collapsed += 1
                continue
            month_picks[key] = {**p, "_rank": i + 1}
        picks_by_month.append(month_picks)
    tickers = sorted({p["ticker"] for picks in picks_by_month for p in picks.values()})
    company_ids = sorted({
        p["company_id"] for picks in picks_by_month for p in picks.values()
        if isinstance(p.get("company_id"), int) and p["company_id"] > 0
    })
    companies = {
        c.ticker: c for c in db.scalars(select(Company).where(Company.ticker.in_(tickers))).all()
    } if tickers else {}
    companies_by_id = {
        c.id: c for c in db.scalars(select(Company).where(Company.id.in_(company_ids))).all()
    } if company_ids else {}
    # La precarga de precios necesita tambien las companias resueltas por id
    # cuyo ticker actual ya no es el congelado.
    for company in companies_by_id.values():
        companies.setdefault(company.ticker, company)

    entry_dates = [
        date.fromisoformat(p["price_date"])
        for picks in picks_by_month
        for p in picks.values()
        if p.get("price_date")
    ]
    cutoff = min(entry_dates) - timedelta(days=2 * MATCH_TOLERANCE_DAYS) if entry_dates else today - timedelta(days=400)
    spy, spy_source = _spy_series(db, cutoff, allow_live=allow_live_spy)
    spy_latest_date = spy[-1][0].isoformat() if spy else None

    # Precarga por lotes de los cierres de todas las compañias del track
    # record: antes eran ~5 SELECTs por pick (855 ms medidos en el barrido
    # 2026-10-31); ahora 1 SELECT constante + lookups en memoria.
    price_targets: list[date] = []
    for idx, snapshot in enumerate(snapshots):
        for key, pick in picks_by_month[idx].items():
            epd = date.fromisoformat(pick["price_date"]) if pick.get("price_date") else None
            if epd is not None:
                price_targets.append(epd)
                horizon_target = epd + timedelta(days=HORIZON_DAYS)
                if horizon_target <= today:
                    price_targets.append(horizon_target)
            exit_idx = _exit_index(picks_by_month, idx, key)
            if exit_idx is not None:
                price_targets.append(snapshots[exit_idx].as_of.date())
    series = _preload_prices(
        db,
        [c.id for c in companies.values()],
        min(price_targets) if price_targets else today,
    )

    # Tabla FX en bloque (1 query) para convertir cada retorno a USD con el
    # tipo fechado de su entrada/salida; cruce por EUR incluido.
    from app.services.portfolio_fx_service import PortfolioFXService

    fx_currencies = {
        currency
        for picks in picks_by_month
        for pick in picks.values()
        if (currency := _resolve_currency(
            pick,
            companies_by_id.get(pick.get("company_id")) or companies.get(pick["ticker"]),
        )[0])
    } | {"EUR"}
    fx_table = PortfolioFXService().fx_table(
        db, currencies=fx_currencies, base_currency=COMPARISON_CURRENCY, as_of_max=today
    )

    rows: list[dict[str, Any]] = []
    for idx, snapshot in enumerate(snapshots):
        for key, pick in sorted(picks_by_month[idx].items()):
            ticker = pick["ticker"]
            company = companies_by_id.get(pick.get("company_id")) or companies.get(ticker)
            entry_price = Decimal(str(pick["price"])) if pick.get("price") else None
            entry_price_date = date.fromisoformat(pick["price_date"]) if pick.get("price_date") else None

            exit_idx = _exit_index(picks_by_month, idx, key)
            exit_snapshot = snapshots[exit_idx] if exit_idx is not None else None
            status = "activo" if exit_snapshot is None else "salio"
            exit_month = exit_price = exit_price_date = None
            exit_pct = spy_pct_exit = None
            exit_end_date = None
            if exit_snapshot is not None:
                exit_month = exit_snapshot.month
                exit_target = exit_snapshot.as_of.date()
                if company is not None:
                    row = _series_price_at(series.get(company.id, []), exit_target)
                    if row is not None:
                        exit_price = float(row.close)
                        exit_price_date = row.date.isoformat()
                        exit_end_date = row.date
                        exit_pct = _pick_return(
                            lambda target, cid=company.id: _series_price_at(
                                series.get(cid, []), target
                            ),
                            row,
                            entry_price,
                            entry_price_date,
                        )
                        spy_point = _price_at_or_before(spy, row.date)
                        spy_entry = _price_at_or_before(spy, entry_price_date) if entry_price_date else None
                        if spy_point and spy_entry:
                            spy_pct_exit = _pct(spy_point[1], spy_entry[1])

            current_price = current_price_date = None
            current_end_date = None
            current_stale = False
            pct_since_entry = spy_pct_since_entry = None
            # En un pick que ya salio, el retorno "desde entrada" es el de la
            # salida; comparar con el precio de hoy mezclaria dos periodos.
            if status == "activo" and company is not None:
                latest = _series_latest(db, series, company.id)
                if latest is not None:
                    current_stale = (today - latest.date).days > STALE_DAYS
                    if not current_stale:
                        current_price = float(latest.close)
                        current_price_date = latest.date.isoformat()
                        current_end_date = latest.date
                        pct_since_entry = _pick_return(
                            lambda target, cid=company.id: _series_price_at(
                                series.get(cid, []), target
                            ),
                            latest,
                            entry_price,
                            entry_price_date,
                        )
                        spy_point = _price_at_or_before(spy, latest.date)
                        spy_entry = _price_at_or_before(spy, entry_price_date) if entry_price_date else None
                        if spy_point and spy_entry:
                            spy_pct_since_entry = _pct(spy_point[1], spy_entry[1])
                    else:
                        current_price_date = latest.date.isoformat()

            pct_90d = spy_pct_90d = None
            horizon_date = None
            horizon_end_date = None
            if entry_price_date is not None:
                horizon_target = entry_price_date + timedelta(days=HORIZON_DAYS)
                horizon_date = horizon_target.isoformat()
                if horizon_target <= today and company is not None:
                    row = _series_price_at(series.get(company.id, []), horizon_target)
                    if row is not None:
                        horizon_end_date = row.date
                        pct_90d = _pick_return(
                            lambda target, cid=company.id: _series_price_at(
                                series.get(cid, []), target
                            ),
                            row,
                            entry_price,
                            entry_price_date,
                        )
                        spy_point = _price_at_or_before(spy, row.date)
                        spy_entry = _price_at_or_before(spy, entry_price_date)
                        if spy_point and spy_entry:
                            spy_pct_90d = _pct(spy_point[1], spy_entry[1])

            currency, currency_source = _resolve_currency(pick, company)
            exit_pct_usd, _ = _pct_usd(fx_table, currency, exit_pct, entry_price_date, exit_end_date)
            pct_since_entry_usd, _ = _pct_usd(
                fx_table, currency, pct_since_entry, entry_price_date, current_end_date
            )
            pct_90d_usd, fx_90d = _pct_usd(
                fx_table, currency, pct_90d, entry_price_date, horizon_end_date
            )
            # Rank ex ante explicito si el snapshot lo congela (8203); si no,
            # la posicion en el array congelado ordenado por score.
            explicit_rank = pick.get("rank")
            rank = explicit_rank if isinstance(explicit_rank, int) and explicit_rank > 0 else pick.get("_rank")

            rows.append(
                {
                    "ticker": ticker,
                    "company_id": pick.get("company_id"),
                    "name": pick.get("name") or (company.name if company else ticker),
                    "currency": currency,
                    "currency_source": currency_source,
                    **({"currency_note": pick["currency_note"]}
                       if currency is None and pick.get("currency_note") else {}),
                    "entry_month": snapshot.month,
                    "entry_price": float(entry_price) if entry_price is not None else None,
                    "entry_price_date": entry_price_date.isoformat() if entry_price_date else None,
                    "status": status,
                    "exit_month": exit_month,
                    "exit_price": exit_price,
                    "exit_price_date": exit_price_date,
                    "exit_pct": exit_pct,
                    "exit_pct_usd": exit_pct_usd,
                    "spy_pct_exit": spy_pct_exit,
                    "current_price": current_price,
                    "current_price_date": current_price_date,
                    "current_stale": current_stale,
                    "pct_since_entry": pct_since_entry,
                    "pct_since_entry_usd": pct_since_entry_usd,
                    "spy_pct_since_entry": spy_pct_since_entry,
                    "horizon_date": horizon_date,
                    "pct_90d": pct_90d,
                    "pct_90d_usd": pct_90d_usd,
                    "fx_90d": fx_90d,
                    "spy_pct_90d": spy_pct_90d,
                    "score": pick.get("score"),
                    "rank": rank,
                    "entry_price_age_days": (
                        (snapshot.as_of.date() - entry_price_date).days
                        if entry_price_date else None
                    ),
                    "pct_90d_net_est": _net_est(pct_90d_usd, _cost_bps(currency)),
                    "spy_pct_90d_net_est": _net_est(spy_pct_90d, COST_ROUND_TRIP_BPS_BENCHMARK),
                }
            )

    rows.sort(key=lambda r: (r["entry_month"], r["ticker"]), reverse=True)
    return {
        "generated_at": generated_at,
        "snapshots_count": len(snapshots),
        "history_label": f"{len(snapshots)} {'mes' if len(snapshots) == 1 else 'meses'} de historial",
        "history_scope": "all_picks",
        "months": months,
        "stale_threshold_days": STALE_DAYS,
        "horizon_days": HORIZON_DAYS,
        "spy": {
            "available": bool(spy),
            "source": spy_source,
            "latest_date": spy_latest_date,
        },
        "picks": rows,
        "counts": {
            "registered_picks": registered_picks,
            "without_ticker": without_ticker,
            "duplicates_collapsed": duplicates_collapsed,
            "table_rows": len(rows),
            "passed_count_total": sum(s.passed_count or 0 for s in snapshots),
            "currency_undeclared_rows": sum(
                1 for r in rows if r["currency_source"] == "undeclared"),
        },
        # Pruebas visibles por cohorte: reglas congeladas (version + params),
        # universo, cuantos pasaron y calidad del precio de entrada. Sin
        # esto la tabla no permite reproducir ni auditar la seleccion.
        "cohorts": [
            {
                "month": s.month,
                "as_of": s.as_of.isoformat(),
                "funnel_version": s.funnel_version,
                "universe_size": s.universe_size,
                "passed_count": s.passed_count,
                "params": (s.payload or {}).get("params") or {},
                "rules_fingerprint": (s.payload or {}).get("rules_fingerprint"),
                "completeness": (s.payload or {}).get("completeness"),
                "picks_with_entry_price": sum(
                    1 for p in picks_by_month[i].values() if p.get("price") is not None
                ),
                "entry_price_stale_gt_7d": sum(
                    1
                    for p in picks_by_month[i].values()
                    if p.get("price_date")
                    and (s.as_of.date() - date.fromisoformat(p["price_date"])).days > STALE_DAYS
                ),
                "non_usd_picks": sum(
                    1
                    for p in picks_by_month[i].values()
                    if (p.get("currency") or "").upper() != "USD"
                ),
            }
            for i, s in enumerate(snapshots)
        ],
        "summary_90d": _summary_90d(rows, today),
        # La seleccion que el usuario ve arriba es el top por score, no los
        # ~400 que pasan el embudo: mismo resumen para el top-20 ex ante.
        "summary_90d_top20": _summary_90d(
            [r for r in rows if r["rank"] is not None and r["rank"] <= TOP_N_ACCOUNTABILITY],
            today,
        ),
        "selection_scope": "all_funnel_passers_not_top_n",
        "benchmark": _benchmark_block(),
        "cost_model": _cost_model(),
        "avisos_pit": list(AVISOS_PIT),
    }



def _snapshot_fingerprint(db: Session) -> tuple:
    """Huella barata (1 SELECT de columnas) que invalida la caché al
    congelarse un snapshot nuevo o cambiar el último."""
    rows = db.execute(
        select(PropickSnapshot.month, PropickSnapshot.as_of, PropickSnapshot.passed_count)
        .order_by(PropickSnapshot.month)
    ).all()
    return tuple((month, as_of.isoformat() if as_of else None, passed) for month, as_of, passed in rows)


def clear_track_record_cache() -> None:
    _track_record_cache.clear()


def build_track_record_cached(
    db: Session,
    *,
    today: date | None = None,
    allow_live_spy: bool = True,
    ttl_seconds: float = TRACK_RECORD_CACHE_TTL_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Lectura con caché fechada (generated_at en el payload).

    La clave incluye el día (los precios «actuales» y la vejez dependen de
    hoy), la huella de snapshots y si se permite SPY en vivo. Se devuelve
    copia profunda: el caller no puede mutar la entrada cacheada.
    """
    today = today or date.today()
    key = (today.isoformat(), allow_live_spy, _snapshot_fingerprint(db))
    now = clock()
    hit = _track_record_cache.get(key)
    if hit is not None and now - hit[0] < ttl_seconds:
        return copy.deepcopy(hit[1])
    payload = build_track_record(db, today=today, allow_live_spy=allow_live_spy)
    # Solo la entrada vigente: sin crecimiento por días/huellas viejas.
    _track_record_cache.clear()
    _track_record_cache[key] = (now, copy.deepcopy(payload))
    return payload
