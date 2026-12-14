"""Look-through de ETF/fondos: exposición indirecta y solapamientos.

La concentración clásica trata un ETF como una sola posición: quien tiene
NVDA en directo y además SMH no ve que su exposición real a NVDA es la suma
de ambas vías, y quien tiene dos ETF temáticos no ve las empresas repetidas
entre ellos. Este módulo cruza los pesos de la cartera con los holdings
oficiales ya guardados (``EtfHolding``, fichero del emisor) y calcula, por
empresa subyacente, peso directo + indirecto (peso del fondo en cartera x
peso de la empresa dentro del fondo).

Honestidad de datos: solo entran fondos con holdings frescos (misma ventana
de 45 días que la tira de noticias ETF); un fondo caducado o sin holdings se
declara en ``funds`` y NO aporta exposición inventada ni se renormaliza el
resto. Los fondos que GerarAI no conoce (sin fuente oficial de holdings) no
se pueden mirar por dentro: no aparecen, y el estado lo dice con
``sin_datos`` cuando ningún fondo conocido tiene datos frescos.
Función pura, sin I/O: el servicio de inteligencia le pasa pesos y filas.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

MAX_AGE_DAYS = 45


def _clean_ticker(raw: Any) -> str:
    return str(raw or "").strip().upper()


def consolidate_fund_symbols(
    weights: dict[str, float], aliases: dict[str, str]
) -> dict[str, float]:
    """Agrupa solo alias declarados por el emisor, sin recortar sufijos a ciegas."""
    result: dict[str, float] = {}
    for symbol, weight in weights.items():
        key = _clean_ticker(symbol)
        canonical = aliases.get(key, key)
        result[canonical] = result.get(canonical, 0.0) + weight
    return result


def portfolio_lookthrough(
    weights: dict[str, float] | None,
    holdings: Iterable[tuple[str, str, float, date]] | None,
    *,
    known_funds: Iterable[str],
    today: date,
    max_age_days: int = MAX_AGE_DAYS,
) -> dict[str, Any]:
    """Exposición efectiva por subyacente y solapamientos directo/indirecto.

    ``weights``: ticker -> fracción de la cartera. ``holdings``: filas
    (fondo, ticker, peso_pct_dentro_del_fondo, fecha_de_corte).
    """
    # Variantes de caja del mismo símbolo suman; un peso negativo (corto)
    # no aporta exposición larga, pero el fondo se declara: antes
    # desaparecía del look-through como si no se tuviera.
    raw_weights: dict[str, float] = {}
    for raw, weight in (weights or {}).items():
        ticker = _clean_ticker(raw)
        value = float(weight)
        if ticker and math.isfinite(value) and value != 0:
            raw_weights[ticker] = raw_weights.get(ticker, 0.0) + value
    clean_weights = {t: w for t, w in raw_weights.items() if w > 0}
    known = {_clean_ticker(fund) for fund in known_funds}
    held_funds = sorted(ticker for ticker in raw_weights if ticker in known)
    if not held_funds:
        return {"status": "sin_datos", "funds": [], "overlaps": []}

    # Por fondo, solo la foto más reciente: mezclar cortes de distinta fecha
    # sumaría dos carteras distintas del mismo fondo.
    by_fund: dict[str, dict[date, dict[str, float]]] = {}
    for fund_raw, ticker_raw, weight_pct, as_of in holdings or []:
        fund, ticker = _clean_ticker(fund_raw), _clean_ticker(ticker_raw)
        pct = float(weight_pct)
        if fund not in held_funds or not ticker or ticker == fund:
            continue
        if not math.isfinite(pct) or pct <= 0 or pct > 100 or not isinstance(as_of, date) or as_of > today:
            continue
        snapshot = by_fund.setdefault(fund, {}).setdefault(as_of, {})
        # Duplicado en el fichero oficial: no se suma dos veces la misma
        # empresa; se conserva el peso mayor (lectura prudente de riesgo).
        snapshot[ticker] = max(pct, snapshot.get(ticker, 0.0))

    cutoff = today - timedelta(days=max_age_days)
    funds: list[dict[str, Any]] = []
    indirect: dict[str, float] = {}
    sources: dict[str, list[dict[str, Any]]] = {}
    fresh_funds = 0
    for fund in held_funds:
        if fund not in clean_weights:
            # Posición corta en el fondo: su exposición indirecta resta,
            # no suma; sin modelarla se declara sin datos, no se ignora.
            funds.append({
                "ticker": fund, "weight": raw_weights[fund], "status": "sin_datos",
                "holdings_as_of": None, "covered_pct": None,
            })
            continue
        snapshots = by_fund.get(fund) or {}
        latest = max(snapshots) if snapshots else None
        if latest is None:
            funds.append({
                "ticker": fund, "weight": clean_weights[fund], "status": "sin_datos",
                "holdings_as_of": None, "covered_pct": None,
            })
            continue
        if latest < cutoff:
            funds.append({
                "ticker": fund, "weight": clean_weights[fund], "status": "caducado",
                "holdings_as_of": latest.isoformat(), "covered_pct": None,
            })
            continue
        constituents = snapshots[latest]
        coverage = math.fsum(constituents.values())
        if coverage > 100 and not math.isclose(coverage, 100):
            # Composición inconsistente (>100 %): no se usa, pero la
            # cobertura real se declara para poder auditar el descarte.
            funds.append({
                "ticker": fund, "weight": clean_weights[fund], "status": "sin_datos",
                "holdings_as_of": latest.isoformat(), "covered_pct": coverage,
            })
            continue
        fresh_funds += 1
        funds.append({
            "ticker": fund, "weight": clean_weights[fund], "status": "fresco",
            "holdings_as_of": latest.isoformat(),
            "covered_pct": coverage,
        })
        for ticker, pct in constituents.items():
            contribution = clean_weights[fund] * pct / 100.0
            indirect[ticker] = indirect.get(ticker, 0.0) + contribution
            sources.setdefault(ticker, []).append(
                {"fund": fund, "indirect": contribution, "weight_pct": pct}
            )

    overlaps = []
    effective_by_ticker: dict[str, float] = {}
    for ticker, indirect_weight in indirect.items():
        direct = clean_weights.get(ticker, 0.0)
        effective_by_ticker[ticker] = direct + indirect_weight
        ticker_sources = sorted(sources[ticker], key=lambda row: -row["indirect"])
        # Solapamiento = la misma empresa por más de una vía: directo + fondo,
        # o repetida en dos o más fondos. Una sola vía indirecta es exposición
        # normal de un fondo diversificado, no un solapamiento que avisar.
        if direct <= 0 and len(ticker_sources) < 2:
            continue
        overlaps.append({
            "ticker": ticker,
            "direct": direct,
            "indirect": indirect_weight,
            "total": direct + indirect_weight,
            "sources": ticker_sources,
        })
    overlaps.sort(key=lambda row: (-row["total"], row["ticker"]))

    if fresh_funds == 0:
        status = "sin_datos"
    elif fresh_funds < len(held_funds) or any(
        not math.isclose(fund["covered_pct"], 100) for fund in funds
    ):
        status = "parcial"
    else:
        status = "ok"
    return {"status": status, "funds": funds, "overlaps": overlaps, "effective_by_ticker": effective_by_ticker}
