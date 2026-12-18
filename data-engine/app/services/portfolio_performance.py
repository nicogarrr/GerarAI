"""TWRR frente a MWRR/XIRR sobre el tramo continuo de instantáneas.

Patrón de los comparables (Wealthfolio/LibreFolio/Portfolio Performance,
ver docs de huecos): enseñar las dos rentabilidades lado a lado.

- TWRR (time-weighted): encadena los ``daily_return`` ya persistidos, que
  excluyen los flujos externos ((NAV - flujo) / NAV previo - 1). Mide la
  gestión, no cuándo entró el dinero.
- MWRR/XIRR (money-weighted): TIR de los flujos del inversor (NAV inicial
  como salida, aportaciones como salida, retiradas y NAV final como
  entrada), con cada flujo fechado en su instantánea (la convención que ya
  usa ``daily_return``: flujo al final del intervalo). Mide la experiencia
  del dinero que entró.
- Efecto timing = MWRR - TWRR anualizado: positivo si aportar cuando se
  aportó ayudó frente a estar siempre invertido.

Sin dependencias nuevas: XIRR por bisección en el mismo intervalo
[-99,99 %, +1.000 %] que el XIRR de inteligencia
(``portfolio_intelligence_service.solve_xirr``): los mismos flujos dan la
misma cifra —o la misma ausencia de cifra— en Inicio, Cartera e
Inteligencia. Nada se inventa: sin tramo continuo, con divisa base
cambiante, con flujos ambiguos o desconocidos, con una foto incompleta
(caja antigua excluida, posiciones sin valorar o solo-posiciones) o con
NAV inicial no positivo, el MWRR va a None con su motivo.
La anualización exige >= 30 días; por debajo, anualizar un tramo corto
inflaría la cifra y el timing no sería comparable.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from statistics import fmean, stdev
from typing import Any

MIN_DAYS_TO_ANNUALIZE = 30
# ACT/365, la misma convención canónica del XIRR de inteligencia
# (portfolio_intelligence_service.solve_xirr, ACT/365F/pyxirr): con
# 365,25 el tearsheet pintaba 10,01 % donde inteligencia pintaba
# 10,00 % para los mismos flujos (-1.000 -> +1.100 en 365 días).
# La anualización del TWRR comparte denominador para que el efecto
# timing (MWRR - TWRR anualizado) reste tasas en la misma convención.
_DAYS_PER_YEAR = 365.0

# Metadatos que invalidan la lectura de flujos del intervalo (la fila
# declara el intervalo que TERMINA en ella, por eso se miran desde la
# segunda foto del tramo).
_FLOW_BLOCKERS = (
    "ambiguous_external_flows",
    "manual_cash_change",
    "unexplained_cash_delta",
    "twr_blocked_by_gap_flows",
    "twr_blocked_by_scope_change",
)
# Metadatos que hacen INCOMPLETO el NAV de la propia foto: la caja antigua
# que ya no se puede arrastrar (``cash_stale_forward``) y lo no valorado
# (``missing_pricing``) quedan FUERA de ``total_value_base``, y una foto
# solo-posiciones no lleva caja. Si la foto base es solo-posiciones
# (500 sin caja) y la final completa (1.050 con caja), el MWRR publicaba
# +110 % donde la rentabilidad real era +5 %; si la foto final excluye la
# caja antigua (550 de posiciones, caja 500 fuera), publicaba -45 % con el
# patrimonio en 1.050. El patrimonio de Inicio/Cartera sí incluye esa
# caja (con su aviso de fechas mezcladas): publicar el MWRR de la foto
# incompleta es la incoherencia. Se mira en TODAS las fotos del tramo,
# base y final incluidas. La caja arrastrada verificada
# (``cash_carried_forward``: sin movimientos desde su fecha y dentro del
# límite) sí está dentro del NAV y no bloquea.
_INCOMPLETE_SNAPSHOT_BLOCKERS = (
    "missing_pricing",
    "cash_stale_forward",
    "positions_only",
)

# Intervalo canónico del XIRR, el mismo de inteligencia: por debajo de
# -99,99 % el descuento explota y por encima de +1.000 % anual la cifra
# no es una rentabilidad útil. Antes este solver buscaba hasta +10.000 %
# en una rejilla gruesa: una ganancia del 2.000 % en un año salía como
# MWRR titular mientras Inteligencia decía «no converge», y con dos
# raíces (10 % y 20 %) la rejilla devolvía la primera mientras
# Inteligencia no publicaba ninguna.
_XIRR_LOW = -0.9999
_XIRR_HIGH = 10.0


TRADING_DAYS_PER_YEAR = 252


def _finite_returns(returns: Sequence[float]) -> list[float] | None:
    values = [float(value) for value in returns]
    if len(values) < 2 or not all(math.isfinite(value) for value in values):
        return None
    return values


def annualized_volatility(
    returns: Sequence[float], *, periods: int = TRADING_DAYS_PER_YEAR
) -> float | None:
    """Volatilidad anualizada canónica de una serie de retornos.

    Desviación típica MUESTRAL (ddof=1, ``statistics.stdev``), la misma
    del tearsheet (``np.std(..., ddof=1)``) y de quantstats/pandas
    (``Series.std()``). Inteligencia usaba ``pstdev`` (ddof=0): para la
    misma serie [2 %, 0 %] pintaba volatilidad 15,87 % y Sharpe 15,87
    donde el tearsheet pintaba 22,45 % y 11,22 (factor sqrt(n/(n-1));
    con 8 retornos, 16,37 %/5,96 frente a 17,50 %/5,58). Una sola
    definición aquí; volatilidad, Sharpe y error de seguimiento de
    todas las superficies salen de esta función. Sin 2 retornos
    finitos no hay cifra, nunca un 0 disfrazado.
    """
    values = _finite_returns(returns)
    if values is None or periods <= 0:
        return None
    return stdev(values) * math.sqrt(periods)


def sharpe_ratio(
    returns: Sequence[float],
    *,
    periods: int = TRADING_DAYS_PER_YEAR,
    risk_free: float = 0.0,
) -> float | None:
    """Sharpe anualizado canónico: media del exceso / volatilidad muestral.

    ``risk_free`` es el retorno sin riesgo POR PERIODO. Serie plana
    (desviación ~0) o con menos de 2 retornos finitos: None, el ratio
    no está definido y no se inventa.
    """
    values = _finite_returns(returns)
    if values is None or periods <= 0 or not math.isfinite(risk_free):
        return None
    excess = [value - risk_free for value in values]
    deviation = stdev(excess)
    if deviation <= 1e-12:
        return None
    return fmean(excess) / deviation * math.sqrt(periods)


def _xirr_npv(flows: list[tuple[date, float]], origin: date, rate: float) -> float:
    try:
        return sum(
            amount / (1.0 + rate) ** ((day - origin).days / _DAYS_PER_YEAR)
            for day, amount in flows
        )
    except OverflowError:
        # Tasa pegada a -100 % y plazo largo: el término dominante es el
        # flujo más lejano; su signo es el del VAN (solo se usa el signo).
        return math.copysign(math.inf, flows[-1][1])


def xirr(cashflows: Sequence[tuple[date, float]]) -> float | None:
    """TIR anual (ACT/365) de flujos fechados; None si no hay raíz única
    afirmable en [-99,99 %, +1.000 %].

    Misma semántica que ``solve_xirr`` de inteligencia (bisección sobre el
    intervalo canónico): si el VAN tiene el mismo signo en los dos
    extremos no se publica cifra —con dos raíces, p. ej. -100, +230 al
    año y -132 a los dos años (raíces 10 % y 20 % exactas), no hay UNA
    rentabilidad que enseñar— y fuera del intervalo tampoco (ganancia
    del 2.000 % en un año: raíz 20,0 > 10). Dentro, la bisección elige
    la misma raíz que Inteligencia para los mismos flujos.
    """
    flows = [
        (day, float(amount)) for day, amount in cashflows
        if amount and math.isfinite(float(amount))
    ]
    if len(flows) != sum(1 for _, amount in cashflows if amount):
        # Un flujo NaN/infinito no es un cero: sin raiz afirmable.
        return None
    if len(flows) < 2:
        return None
    flows.sort(key=lambda item: item[0])
    origin = flows[0][0]
    if flows[-1][0] == origin:
        return None
    if not (any(amount < 0 for _, amount in flows) and any(amount > 0 for _, amount in flows)):
        return None
    low, high = _XIRR_LOW, _XIRR_HIGH
    if _xirr_npv(flows, origin, low) * _xirr_npv(flows, origin, high) > 0:
        return None
    middle = low
    for _ in range(200):
        middle = (low + high) / 2
        if abs(_xirr_npv(flows, origin, middle)) < 1e-8:
            break
        if _xirr_npv(flows, origin, low) * _xirr_npv(flows, origin, middle) <= 0:
            high = middle
        else:
            low = middle
    return middle


def _annualize(cumulative: float | None, days: int) -> float | None:
    if cumulative is None or days < MIN_DAYS_TO_ANNUALIZE or cumulative <= -1.0:
        return None
    return (1.0 + cumulative) ** (_DAYS_PER_YEAR / days) - 1.0


def performance_from_segment(
    segment: Sequence[Any],
    returns: Sequence[float],
) -> dict[str, Any]:
    """Bloque TWRR/MWRR del tramo continuo (base incluida en ``segment``).

    ``segment[0]`` es la foto base y ``returns`` los retornos de las fotos
    siguientes, en el mismo orden. Cada fila expone ``snapshot_date``,
    ``total_value_base``, ``net_external_flow_base``, ``base_currency`` y
    ``metadata_`` (PortfolioDailySnapshot o un doble con esos atributos).
    """
    result: dict[str, Any] = {
        "status": "insufficient_data",
        "reason": None,
        "start_date": None,
        "end_date": None,
        "days": None,
        "base_currency": None,
        "twrr_cumulative": None,
        "twrr_annualized": None,
        "mwrr_xirr": None,
        "timing_effect": None,
        "net_external_flow_base": None,
        "method": "twrr_chain_vs_xirr_snapshot_flows_v2",
    }
    if len(segment) < 2 or not returns:
        result["reason"] = "sin_tramo_continuo"
        return result
    if len(returns) not in (len(segment) - 1, len(segment)):
        # TWRR de un tramo y flujos de otro no son comparables: el
        # timing saldria de restar periodos distintos.
        result["reason"] = "retornos_desalineados"
        return result
    if any(not math.isfinite(float(ret)) for ret in returns):
        result["reason"] = "retorno_no_finito"
        return result
    dates = [row.snapshot_date for row in segment]
    if any(later <= earlier for earlier, later in zip(dates, dates[1:])):
        result["reason"] = "fechas_no_crecientes"
        return result

    if len(segment) == len(returns):
        # Sin foto base: el primer retorno encadena contra una foto que no
        # esta en el tramo; el TWRR acumulado vale, el XIRR no tiene NAV
        # inicial fechado y no se inventa.
        wealth = 1.0
        for ret in returns:
            wealth *= 1.0 + float(ret)
        result.update(
            status="ok",
            reason="sin_foto_base",
            end_date=segment[-1].snapshot_date.isoformat(),
            base_currency=segment[-1].base_currency,
            twrr_cumulative=wealth - 1.0,
        )
        return result
    base, end = segment[0], segment[-1]
    days = (end.snapshot_date - base.snapshot_date).days
    result.update(
        start_date=base.snapshot_date.isoformat(),
        end_date=end.snapshot_date.isoformat(),
        days=days,
        base_currency=base.base_currency,
    )
    if days <= 0:
        result["reason"] = "tramo_sin_duracion"
        return result

    wealth = 1.0
    for ret in returns:
        wealth *= 1.0 + float(ret)
    twrr_cumulative = wealth - 1.0
    twrr_annualized = _annualize(twrr_cumulative, days)
    result["twrr_cumulative"] = twrr_cumulative
    result["twrr_annualized"] = twrr_annualized

    if any(row.base_currency != base.base_currency for row in segment):
        result["reason"] = "divisa_base_cambiante"
        return result
    if any((row.metadata_ or {}).get(key) for row in segment[1:] for key in _FLOW_BLOCKERS):
        result["reason"] = "flujos_ambiguos"
        return result
    incomplete = {
        key
        for row in segment
        for key in _INCOMPLETE_SNAPSHOT_BLOCKERS
        if (row.metadata_ or {}).get(key)
    }
    if incomplete:
        # Motivo accionable, no un genérico: caja antigua se arregla
        # sincronizando/importando un extracto posterior; posiciones sin
        # valorar, refrescando precios. El genérico queda para el resto
        # (foto solo-posiciones).
        if "cash_stale_forward" in incomplete:
            result["reason"] = "caja_antigua"
        elif "missing_pricing" in incomplete:
            result["reason"] = "posiciones_sin_valorar"
        else:
            result["reason"] = "foto_incompleta"
        return result
    if base.total_value_base is None or end.total_value_base is None:
        result["reason"] = "foto_incompleta"
        return result
    base_nav = float(base.total_value_base)
    end_nav = float(end.total_value_base)
    if not (math.isfinite(base_nav) and math.isfinite(end_nav)) or base_nav <= 0:
        result["reason"] = "nav_inicial_no_positivo"
        return result

    flows: list[tuple[date, float]] = [(base.snapshot_date, -base_nav)]
    net_flow = 0.0
    for row in segment[1:]:
        if row.net_external_flow_base is None:
            # Flujo desconocido no es flujo cero: NAV 1.000 -> 2.000 con
            # una aportación de 1.000 sin registrar salía como MWRR
            # +100 % (la aportación contada como ganancia).
            result["reason"] = "flujo_desconocido"
            return result
        flow = float(row.net_external_flow_base)
        if not math.isfinite(flow):
            result["reason"] = "flujo_no_finito"
            return result
        net_flow += flow
        if flow:
            flows.append((row.snapshot_date, -flow))
    flows.append((end.snapshot_date, end_nav))
    result["net_external_flow_base"] = net_flow

    if days < MIN_DAYS_TO_ANNUALIZE:
        result["status"] = "ok"
        result["reason"] = "tramo_corto_sin_anualizar"
        return result
    mwrr = xirr(flows)
    if mwrr is None:
        result["reason"] = "xirr_sin_raiz"
        return result
    result["status"] = "ok"
    result["mwrr_xirr"] = mwrr
    if twrr_annualized is not None:
        result["timing_effect"] = mwrr - twrr_annualized
    return result
