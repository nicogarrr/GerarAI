"""Point-in-time market diagnostics; absent inputs never become zeros."""
from __future__ import annotations

from datetime import date, timedelta
from math import isfinite

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, MarketObservation, MarketPrice, Position


def paired_beta(asset: dict[date, float], benchmark: dict[date, float], sessions: int) -> dict:
    """Exactly N matched daily return sessions; no forward filling or synthetic closes."""
    if sessions not in (63, 252):
        raise ValueError("Horizonte no soportado")
    dates = sorted(set(asset) & set(benchmark))
    pairs = []
    benchmark_dates = set(benchmark)
    for prior, current in zip(dates, dates[1:], strict=False):
        # The two series must each have a valid close at both endpoints.
        a0, a1, b0, b1 = asset[prior], asset[current], benchmark[prior], benchmark[current]
        # A benchmark session omitted by the asset is missing data, not a multi-day return.
        if any(prior < day < current for day in benchmark_dates):
            continue
        if all(isfinite(v) and v > 0 for v in (a0, a1, b0, b1)):
            a_ret, b_ret = a1 / a0 - 1, b1 / b0 - 1
            # Un salto extremo entre cierres validos desborda el retorno a
            # infinito: la sesion no es computable y se descarta, nunca se
            # deja pasar un NaN como beta disponible.
            if isfinite(a_ret) and isfinite(b_ret):
                pairs.append((current, a_ret, b_ret))
    if len(pairs) < sessions:
        return {"status": "sin datos", "required_sessions": sessions, "paired_sessions": len(pairs)}
    window = pairs[-sessions:]
    if any((b[0] - a[0]).days > 5 for a, b in zip(window, window[1:], strict=False)):
        return {"status": "sin datos", "reason": "sesiones discontinuas"}
    asset_returns, market_returns = np.array([(row[1], row[2]) for row in window]).T
    variance = np.var(market_returns, ddof=1)
    if not isfinite(variance) or variance <= 0:
        return {"status": "sin datos", "reason": "varianza de benchmark nula"}
    beta = float(np.cov(asset_returns, market_returns, ddof=1)[0, 1] / variance)
    if not isfinite(beta):
        return {"status": "sin datos", "reason": "beta no computable"}
    return {"status": "disponible", "beta": round(beta, 4),
            "sessions": sessions, "from": window[0][0].isoformat(), "to": window[-1][0].isoformat(),
            "method": "cov(retorno activo, retorno S&P 500) / var(retorno S&P 500); cierres ajustados pareados"}


def top_ten_concentration(constituents: set[str], market_caps: dict[str, tuple[float, str, date]], as_of: date) -> dict:
    """Only complete dated, positive, sourced constituent market caps qualify."""
    if len(constituents) < 10:
        return {"status": "sin datos", "reason": "universo de constituyentes incompleto"}
    if set(market_caps) != constituents or any(
        not isfinite(cap) or cap <= 0 or not source or dated != as_of
        for cap, source, dated in market_caps.values()
    ):
        return {"status": "sin datos", "reason": "capitalizaciones positivas y fechadas incompletas"}
    total = sum(value[0] for value in market_caps.values())
    leaders = sorted(market_caps, key=lambda symbol: market_caps[symbol][0], reverse=True)[:10]
    leaders_sum = sum(market_caps[symbol][0] for symbol in leaders)
    # Capitalizaciones finitas pero enormes desbordan la suma a infinito: la
    # fraccion no es computable y se declara sin datos, nunca NaN ni 0.
    if not isfinite(total) or not isfinite(leaders_sum):
        return {"status": "sin datos", "reason": "capitalizaciones fuera de rango computable"}
    return {"status": "disponible", "fraction": leaders_sum / total,
            "leaders": leaders, "constituents": len(constituents), "date": as_of.isoformat()}


# El factsheet del S&P 500 se publica a mes cerrado (AS OF <fin de mes>) y llega
# pocos dias despues. 45 dias es el techo: pasada esa ventana el peso publicado
# ya no describe la concentracion de la fecha pedida y se declara no disponible
# en vez de dejar que un dato viejo parezca fresco.
SP500_FACTSHEET_MAX_AGE_DAYS = 45

SP500_TOP_TEN_METHOD = (
    "peso de los 10 mayores constituyentes publicado por el proveedor del indice "
    "(capitalizacion flotante del S&P 500), tal cual: no es un calculo propio con "
    "precios ni capitalizaciones propios, y no se reinterpreta"
)


def sp500_top_ten_concentration(as_of: date) -> dict:
    """Concentracion top-10 del S&P 500 desde el snapshot en disco, con vintage.

    El snapshot trae su propio ``as_of``: responde para fechas >= ``as_of`` y
    para fechas anteriores devuelve "sin datos" con el motivo, porque un peso
    publicado despues no describe un indice pasado. La ausencia nunca es 0 ni
    una lista vacia: siempre lleva ``reason`` y, cuando existe, las fechas y la
    URL que explican por que no se puede affirmar.
    """
    from app.services.connectors.sp500_factsheet import read_factsheet, top_ten_weight_pct

    source = read_factsheet(as_of)
    if not source.get("available"):
        payload = {
            "status": "sin datos",
            "available": False,
            "index": source.get("index", "S&P 500"),
            "reason": source["reason"],
            "detail": source.get("detail"),
            "snapshot_dir": source.get("snapshot_dir"),
        }
        for key in (
            "requested_date",
            "snapshot_as_of",
            "snapshot_source",
            "snapshot_source_url",
            "snapshot_source_tier",
            "snapshot_synced_at",
        ):
            if source.get(key) is not None:
                payload[key] = source[key]
        return payload
    snapshot = source["payload"]
    metrics = snapshot.get("metrics") or {}
    weight = top_ten_weight_pct(snapshot)
    # Procedencia comun a las tres salidas: aunque no haya numero, el consumidor
    # sabe que snapshot se ha mirado, de que dia es y de donde sale.
    base = {
        "index": source["index"],
        "requested_date": source["requested_date"],
        "date": source["snapshot_as_of"],
        "snapshot_as_of": source["snapshot_as_of"],
        "constituents": metrics.get("constituents"),
        "source": snapshot.get("source"),
        "source_url": snapshot.get("source_url"),
        "source_tier": snapshot.get("source_tier"),
        "synced_at": snapshot["synced_at"].isoformat(),
        "method": SP500_TOP_TEN_METHOD,
    }
    if weight is None:
        # La fuente declara composicion pero no pesos: no se inventa ningun peso.
        return {**base, "status": "sin datos", "available": False,
                "reason": "index_weights_not_published_by_source",
                "detail": f"el snapshot {source['snapshot_as_of']} no publica pesos por constituyente"}
    age = (as_of - snapshot["as_of"]).days
    if age > SP500_FACTSHEET_MAX_AGE_DAYS:
        return {**base, "status": "sin datos", "available": False,
                "reason": "snapshot_too_stale_for_requested_date", "age_days": age,
                "max_age_days": SP500_FACTSHEET_MAX_AGE_DAYS,
                "detail": f"snapshot de {age} dias para una fecha pedida de hoy: no describe esa fecha"}
    largest = metrics.get("weight_largest_pct")
    return {
        **base,
        "status": "disponible",
        "available": True,
        "fraction": round(weight / 100.0, 6),
        "fraction_unit": "proporcion de la capitalizacion flotante del indice",
        "weight_top_ten_pct": weight,
        "weight_largest_pct": largest if isinstance(largest, int | float) and not isinstance(largest, bool) else None,
        "age_days": age,
    }



def filtered_hmm(points: list[tuple[date, float, float]], *, min_training: int = 126) -> dict:
    """Train on observations before t and filter through t, never smooth from future t+1."""
    if len(points) < min_training + 1 or points != sorted(points, key=lambda row: row[0]) or len({row[0] for row in points}) != len(points):
        return {"status": "sin datos", "reason": "historial insuficiente"}
    try:
        from hmmlearn.hmm import GaussianHMM

        data = np.asarray([row[1:] for row in points], dtype=float)
        if not np.isfinite(data).all():
            return {"status": "sin datos", "reason": "valores inválidos"}
        train = data[:-1]
        mean, std = train.mean(axis=0), train.std(axis=0)
        if np.any(std <= 0):
            return {"status": "sin datos", "reason": "serie constante"}
        normalized = (data - mean) / std
        model = GaussianHMM(n_components=2, covariance_type="diag", n_iter=100, random_state=29)
        model.fit(normalized[:-1])
        if not model.monitor_.converged:
            return {"status": "sin datos", "reason": "ajuste no convergente"}
        # Last row's backward probability is one; posterior there is filtered.
        _, posteriors = model.score_samples(normalized)
        probabilities = posteriors[-1]
        if not np.isfinite(probabilities).all():
            return {"status": "sin datos", "reason": "probabilidad inválida"}
        return {"status": "disponible", "date": points[-1][0].isoformat(),
                "trained_through": points[-2][0].isoformat(), "training_sessions": len(train),
                "probabilities": {f"state_{idx}": round(float(prob), 6) for idx, prob in enumerate(probabilities)},
                "method": "HMM gaussiano de 2 estados; filtro hacia adelante; estados sin etiqueta económica"}
    except (ValueError, FloatingPointError, ImportError):
        return {"status": "sin datos", "reason": "modelo no disponible"}


def observed_hmm(db: Session, as_of: date, generated_at) -> dict:
    rows = db.scalars(select(MarketObservation).where(
        MarketObservation.metric_key.in_(("vix_us", "high_yield_spread_us")),
        MarketObservation.status == "observed", MarketObservation.observation_date <= as_of,
        MarketObservation.fetched_at <= generated_at,
    ).order_by(MarketObservation.observation_date, MarketObservation.fetched_at, MarketObservation.id)).all()
    series: dict[str, dict[date, float]] = {"vix_us": {}, "high_yield_spread_us": {}}
    for row in rows:
        series[row.metric_key][row.observation_date] = float(row.value)
    paired_days = sorted(set(series["vix_us"]) & set(series["high_yield_spread_us"]))
    if not paired_days or paired_days[-1] < as_of - timedelta(days=5):
        return {"status": "sin datos", "reason": "observaciones recientes ausentes"}
    return filtered_hmm([(day, series["vix_us"][day], series["high_yield_spread_us"][day]) for day in paired_days])


def portfolio_beta(db: Session, as_of: date) -> dict:
    """Per-symbol betas for CURRENT tenant holdings; not a portfolio beta."""
    benchmark = db.scalar(select(Company).where(Company.ticker == "^GSPC"))
    positions = db.scalars(select(Position).where(Position.quantity > 0)).all()
    company_ids = {p.company_id for p in positions}
    if not benchmark or not positions:
        return {"status": "sin datos", "reason": "sin posiciones o benchmark S&P 500", "positions": {},
                "scope": "betas individuales de las posiciones actuales; no beta agregada"}
    rows = db.scalars(select(MarketPrice).where(
        MarketPrice.company_id.in_(company_ids | {benchmark.id}), MarketPrice.date <= as_of,
        MarketPrice.date >= as_of - timedelta(days=550),
    ).order_by(MarketPrice.date.desc())).all()
    prices: dict[int, dict[date, float]] = {i: {} for i in company_ids | {benchmark.id}}
    for row in rows:
        if row.adj_close and row.adj_close > 0:
            prices[row.company_id][row.date] = float(row.adj_close)
    results = {}
    if not prices[benchmark.id]:
        return {"status": "sin datos", "reason": "benchmark S&P 500 sin cierres ajustados", "positions": {},
                "scope": "betas individuales de las posiciones actuales; no beta agregada"}
    for company_id in sorted(company_ids):
        if company_id == benchmark.id:
            continue  # S&P 500 vs itself is not a useful portfolio diagnostic.
        results[str(company_id)] = {str(n): paired_beta(prices[company_id], prices[benchmark.id], n) for n in (63, 252)}
    return {"scope": "posiciones actuales al consultar, beta individual por compañía; no beta agregada de cartera",
            "status": "disponible" if results and any(v["63"]["status"] == "disponible" for v in results.values()) else "sin datos",
            "benchmark": "^GSPC", "positions": results}
