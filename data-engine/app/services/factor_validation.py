"""Validación fuera de muestra de una puntuación (pro_score y factores).

Patrón alphalens/Qlib con implementación propia y sin dependencias:
la señal se observa en ``t`` y la entrada es en ``t+1`` o después
(``entry_date > signal_date`` es obligatorio; si no, la observación se
descarta y se cuenta, nunca se usa con fuga temporal).

Entrada: panel de observaciones {signal_date, entry_date, ticker, score,
entry_price, exit_prices: {horizonte_dias: precio}}. El retorno forward de
cada horizonte es exit/entry - 1, calculado aquí: el llamante no puede
colar un retorno ya cocinado con otra ventana.

Salida por horizonte, promediando primero dentro de cada fecha de señal
(cada fecha pesa igual, no cada fila):
- IC (Pearson score-retorno) y Rank IC (Spearman) medios, con su
  desviación entre fechas y el cociente media/desviación (ICIR).
- Cuantiles: retorno medio del cuantil inferior/superior y su diferencia
  (spread), con N cuantiles por fecha (5 por defecto).
- Decaimiento: la misma tabla por horizonte creciente; si el IC se apaga
  al alargar el horizonte, la señal es de corto plazo y se ve.

Fechas con menos de ``min_names`` nombres no entran (un IC con 3 valores
es ruido con decimales). Sin panel histórico persistido de pro_score esta
es la máquina de medir; no afirma nada sobre la puntuación actual.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from app.services.expert_bench import rank_ic


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 3:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    vx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    vy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return None if vx == 0 or vy == 0 else cov / (vx * vy)


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _stdev(values: Sequence[float]) -> float | None:
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))


def _quantile_means(pairs: Sequence[tuple[float, float]], quantiles: int) -> list[float] | None:
    """Retorno medio por cuantil de score (orden ascendente) en una fecha."""
    if len(pairs) < quantiles:
        return None
    ordered = sorted(pairs, key=lambda pair: pair[0])
    buckets: list[list[float]] = [[] for _ in range(quantiles)]
    for index, (_, ret) in enumerate(ordered):
        buckets[min(index * quantiles // len(ordered), quantiles - 1)].append(ret)
    if any(not bucket for bucket in buckets):
        return None
    return [sum(bucket) / len(bucket) for bucket in buckets]


def validate_factor(
    observations: Sequence[Mapping[str, Any]],
    *,
    quantiles: int = 5,
    min_names: int = 10,
) -> dict[str, Any]:
    """IC/RankIC/cuantiles/decaimiento de un panel señal t -> entrada t+1."""
    if quantiles < 2:
        raise ValueError("quantiles debe ser >= 2")
    if min_names < max(3, quantiles):
        raise ValueError("min_names debe ser >= max(3, quantiles)")

    # (horizonte, fecha señal) -> [(score, retorno forward)]
    by_horizon_date: dict[tuple[int, date], list[tuple[float, float]]] = defaultdict(list)
    rejected = {"lookahead": 0, "invalid": 0}
    used = 0
    for obs in observations:
        try:
            signal_date = date.fromisoformat(str(obs["signal_date"]))
            entry_date = date.fromisoformat(str(obs["entry_date"]))
            score = float(obs["score"])
            entry_price = float(obs["entry_price"])
            exits = obs["exit_prices"]
        except (KeyError, TypeError, ValueError):
            rejected["invalid"] += 1
            continue
        if entry_date <= signal_date:
            rejected["lookahead"] += 1
            continue
        if not (math.isfinite(score) and math.isfinite(entry_price) and entry_price > 0):
            rejected["invalid"] += 1
            continue
        if not isinstance(exits, Mapping) or not exits:
            rejected["invalid"] += 1
            continue
        row_used = False
        for horizon_raw, exit_raw in exits.items():
            try:
                horizon = int(horizon_raw)
                exit_price = float(exit_raw)
            except (TypeError, ValueError):
                continue
            if horizon <= 0 or not math.isfinite(exit_price) or exit_price <= 0:
                continue
            by_horizon_date[(horizon, signal_date)].append(
                (score, exit_price / entry_price - 1.0)
            )
            row_used = True
        if row_used:
            used += 1
        else:
            rejected["invalid"] += 1

    horizons: dict[int, dict[str, Any]] = {}
    for horizon in sorted({h for h, _ in by_horizon_date}):
        ics: list[float] = []
        rank_ics: list[float] = []
        quantile_rows: list[list[float]] = []
        n_names = 0
        dates_used = 0
        for (h, _signal_date), pairs in sorted(by_horizon_date.items()):
            if h != horizon or len(pairs) < min_names:
                continue
            dates_used += 1
            n_names += len(pairs)
            scores = [pair[0] for pair in pairs]
            rets = [pair[1] for pair in pairs]
            ic = _pearson(scores, rets)
            if ic is not None:
                ics.append(ic)
            ric = rank_ic(scores, rets)
            if ric is not None:
                rank_ics.append(ric)
            qmeans = _quantile_means(pairs, quantiles)
            if qmeans is not None:
                quantile_rows.append(qmeans)
        ic_mean, ic_std = _mean(ics), _stdev(ics)
        quantile_means = (
            [
                _mean([row[q] for row in quantile_rows])
                for q in range(quantiles)
            ]
            if quantile_rows
            else None
        )
        horizons[horizon] = {
            "horizon_days": horizon,
            "n_dates": dates_used,
            "n_observations": n_names,
            "ic_mean": ic_mean,
            "ic_std": ic_std,
            "icir": (ic_mean / ic_std) if ic_mean is not None and ic_std else None,
            "rank_ic_mean": _mean(rank_ics),
            "quantile_mean_returns": quantile_means,
            "top_minus_bottom": (
                quantile_means[-1] - quantile_means[0]  # type: ignore[operator]
                if quantile_means
                and quantile_means[-1] is not None
                and quantile_means[0] is not None
                else None
            ),
        }

    return {
        "status": "ok" if any(h["n_dates"] for h in horizons.values()) else "insufficient_data",
        "method": "factor_ic_rankic_quantiles_t_plus_1_v1",
        "quantiles": quantiles,
        "min_names": min_names,
        "observations_used": used,
        "rejected": rejected,
        "horizons": [horizons[h] for h in sorted(horizons)],
    }
