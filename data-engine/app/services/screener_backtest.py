"""Backtest point-in-time (PIT) de un screener: puro, sin BD ni red.

La pregunta que responde: «si en cada rebalanceo hubiera aplicado este
filtro solo con lo que el mercado ya sabía ese día, ¿qué habría pasado?».

Reglas anti-lookahead, todas comprobables en la salida:

* Cada observación fundamental lleva ``known_at`` (la fecha en que se
  publicó el filing del que sale la cifra, ``financial_facts.filed``; en
  métricas calculadas, el ``filed`` más tardío de sus hechos fuente).
  En la fecha de decisión solo se usa la última observación con
  ``known_at <= decision``. Una cifra sin fecha de publicación no entra:
  el cargador la excluye y lo cuenta, nunca se le inventa una fecha.
* La decisión se toma al cierre del último día de sesión del periodo
  (mes o trimestre) y se ejecuta al cierre de la SIGUIENTE sesión:
  ni siquiera el precio del día de la señal se usa para comprar.
* Dato ausente o caduco (publicado hace más de ``MAX_STALE_DAYS``) =
  empresa fuera en ese rebalanceo, contada en la auditoría. Nunca se
  imputa ni se arrastra el valor actual hacia el pasado.
* Costes por lado (comisión + deslizamiento, en puntos básicos) sobre
  todo lo negociado, compras y ventas. Se simula también el bruto sin
  costes para que el arrastre sea visible, no escondido.
* Benchmark comprar-y-mantener desde la primera ejecución, con el mismo
  coste de entrada por lado que paga la estrategia.

Sesgos que este motor NO puede eliminar y declara en ``avisos``:
supervivencia (el universo es el de empresas que hoy están en la BD;
las que desaparecieron sin dejar fila no están), reexpresión (la
ingesta guarda la última cifra reexpresada con su fecha de filing, no
la primera publicada), impuestos y FX fuera, tipo sin riesgo 0 en el
Sharpe, y dividendos según la base de precio que declare el cargador.
"""

from __future__ import annotations

import math
import operator
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import mean, pstdev

INITIAL_CAPITAL = 100.0
MAX_STALE_DAYS = 550  # ~18 meses: un anual sin republicar ya no describe hoy
_COMPARATORS = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
}


@dataclass(frozen=True)
class Criterion:
    metric: str
    operator: str
    threshold: float


@dataclass(frozen=True)
class Observation:
    ticker: str
    metric: str
    value: float
    known_at: date
    period_end: date | None = None
    # Desempate entre fuentes del mismo día: la métrica calculada (2)
    # manda sobre el hecho crudo (1) porque es la que el screener sirve.
    priority: int = 1


def _finite(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


class _Series:
    """Precios ordenados con búsqueda del último cierre <= fecha."""

    def __init__(self, points: Sequence[tuple[date, float]]):
        clean = sorted(
            (day, price)
            for day, raw in points
            if (price := _finite(raw)) is not None and price > 0
        )
        self.dates = [day for day, _ in clean]
        self.prices = [price for _, price in clean]
        self.by_date = dict(clean)

    def last_on_or_before(self, day: date) -> float | None:
        idx = bisect_right(self.dates, day) - 1
        return self.prices[idx] if idx >= 0 else None


def _decision_dates(calendar: list[date], rebalance: str) -> list[date]:
    """Último día de sesión de cada mes/trimestre presente en el calendario."""
    last: dict[tuple[int, int], date] = {}
    for day in calendar:
        bucket = day.month if rebalance == "monthly" else (day.month - 1) // 3
        last[(day.year, bucket)] = day
    return sorted(last.values())


def _metrics(curve: list[tuple[date, float]], initial_capital: float) -> dict | None:
    if len(curve) < 2 or curve[0][1] <= 0:
        return None
    days = (curve[-1][0] - curve[0][0]).days
    # La primera observación ya descuenta el coste de entrada. El retorno
    # total y anualizado se miden desde el capital anterior a la compra.
    total = curve[-1][1] / initial_capital - 1.0
    cagr = (1.0 + total) ** (365.25 / days) - 1.0 if days > 0 and total > -1 else None
    returns = [
        curve[i][1] / curve[i - 1][1] - 1.0
        for i in range(1, len(curve))
        if curve[i - 1][1] > 0
    ]
    vol = pstdev(returns) * math.sqrt(252) if len(returns) > 1 else None
    sharpe = (
        mean(returns) / pstdev(returns) * math.sqrt(252)
        if len(returns) > 1 and pstdev(returns) > 0
        else None
    )
    peak, max_dd = initial_capital, 0.0
    for _, value in curve:
        peak = max(peak, value)
        if peak > 0:
            max_dd = min(max_dd, value / peak - 1.0)
    return {
        "retorno_total": total,
        "cagr": cagr,
        "volatilidad_anual": vol,
        "sharpe": sharpe,
        "max_drawdown": max_dd,
        "valor_final": curve[-1][1],
    }


class _UnverifiedClose(Exception):
    def __init__(self, day: date, tickers: list[str], *, final: bool = False):
        self.day = day
        self.tickers = tickers
        self.final = final


def _simulate(
    calendar: list[date],
    series: Mapping[str, _Series],
    executions: list[tuple[date, list[str]]],
    rate: float,
) -> dict:
    """Equiponderado entre ejecuciones; coste sobre todo lo negociado."""
    cash, shares = INITIAL_CAPITAL, {}
    curve: list[tuple[date, float]] = []
    periods: list[dict] = []
    total_cost, total_turnover = 0.0, 0.0
    exec_map = dict(executions)
    first_exec = executions[0][0]
    value_at_exec: list[float] = []

    def portfolio_value(day: date) -> float:
        total = cash
        for ticker, qty in shares.items():
            price = series[ticker].last_on_or_before(day)
            if price is not None:
                total += qty * price
        return total

    for day in calendar:
        if day < first_exec:
            continue
        if day in exec_map:
            missing = sorted(ticker for ticker in shares if day not in series[ticker].by_date)
            if missing:
                # El último cierre no es un precio ejecutable para vender ni
                # un valor que permita calcular el tamaño del nuevo rebalanceo.
                raise _UnverifiedClose(day, missing)
            before = portfolio_value(day)
            value_at_exec.append(before)
            selected = exec_map[day]
            target = {t: before / len(selected) for t in selected} if selected else {}
            current = {
                t: qty * (series[t].last_on_or_before(day) or 0.0)
                for t, qty in shares.items()
            }
            traded = sum(
                abs(target.get(t, 0.0) - current.get(t, 0.0))
                for t in set(target) | set(current)
            )
            cost = traded * rate
            total_cost += cost
            turnover = traded / 2.0 / before if before > 0 else 0.0
            total_turnover += turnover
            periods.append(
                {"ejecucion": day.isoformat(), "rotacion": turnover, "coste": cost}
            )
            investable = max(before - cost, 0.0)
            shares = {
                t: (investable / len(selected)) / series[t].by_date[day]
                for t in selected
            }
            cash = investable - sum(
                qty * series[t].by_date[day] for t, qty in shares.items()
            )
        curve.append((day, portfolio_value(day)))
    last_day = calendar[-1]
    missing = sorted(ticker for ticker in shares if last_day not in series[ticker].by_date)
    if missing:
        raise _UnverifiedClose(last_day, missing, final=True)
    return {
        "curve": curve,
        "periods": periods,
        "costes_totales": total_cost,
        "rotacion_total": total_turnover,
        "value_at_exec": value_at_exec,
    }


def run_screener_backtest(
    *,
    criteria: Sequence[Criterion],
    ranking_metric: str,
    ranking_direction: str = "desc",
    top_n: int = 10,
    rebalance: str = "quarterly",
    observations: Sequence[Observation],
    prices: Mapping[str, Sequence[tuple[date, float]]],
    benchmark: Sequence[tuple[date, float]],
    benchmark_name: str = "SPY",
    commission_bps: float = 5.0,
    slippage_bps: float = 10.0,
    price_basis: str = "adj_close",
) -> dict:
    if not criteria:
        raise ValueError("Define al menos un criterio")
    if ranking_direction not in ("asc", "desc"):
        raise ValueError("ranking_direction debe ser asc o desc")
    if rebalance not in ("monthly", "quarterly"):
        raise ValueError("rebalance debe ser monthly o quarterly")
    if not 1 <= top_n <= 50:
        raise ValueError("top_n debe estar entre 1 y 50")
    for item in criteria:
        if item.operator not in _COMPARATORS or _finite(item.threshold) is None:
            raise ValueError(f"Criterio no válido: {item.metric} {item.operator}")
    for bps in (commission_bps, slippage_bps):
        if _finite(bps) is None or not 0 <= bps <= 1000:
            raise ValueError("Los costes deben estar entre 0 y 1000 puntos básicos")

    avisos = [
        "Universo de hoy: las empresas que desaparecieron sin dejar fila en la "
        "base de datos no están (sesgo de supervivencia); el resultado es una "
        "cota optimista, no una promesa.",
        "La ingesta guarda la última cifra reexpresada con su fecha de filing, "
        "no la primera publicada: una reexpresión posterior puede cambiar el "
        "valor que aquí se usa desde su fecha de publicación.",
        "Sin impuestos ni conversión de divisa. Sharpe con tipo sin riesgo 0.",
        (
            "Precios ajustados por splits y dividendos (adj_close)."
            if price_basis == "adj_close"
            else "Precios sin ajustar por dividendos: el retorno no los incluye."
        ),
    ]
    supuestos = {
        "comision_bps": commission_bps,
        "slippage_bps": slippage_bps,
        "coste_por_lado_bps": commission_bps + slippage_bps,
        "rebalanceo": rebalance,
        "top_n": top_n,
        "benchmark": benchmark_name,
        "base_precio": price_basis,
        "ejecucion": "cierre de la sesión siguiente a la decisión",
        "dato_caduco_dias": MAX_STALE_DAYS,
    }

    bench = _Series(benchmark)
    series = {ticker: _Series(points) for ticker, points in prices.items()}
    calendar = bench.dates or sorted({d for s in series.values() for d in s.dates})
    if len(calendar) < 40:
        return _insuficiente(supuestos, avisos, "Historia de precios insuficiente.")

    # Observaciones ordenadas por (ticker, métrica) para el corte PIT.
    by_key: dict[tuple[str, str], list[Observation]] = {}
    for obs in observations:
        if _finite(obs.value) is not None:
            by_key.setdefault((obs.ticker, obs.metric), []).append(obs)
    for rows in by_key.values():
        rows.sort(
            key=lambda o: (o.known_at, o.period_end or o.known_at, o.priority)
        )
    metrics_needed = {c.metric for c in criteria} | {ranking_metric}
    tickers = sorted({t for t, m in by_key if m in metrics_needed})

    known_index = {key: [o.known_at for o in rows] for key, rows in by_key.items()}

    def latest(ticker: str, metric: str, decision: date) -> Observation | None:
        rows = by_key.get((ticker, metric), [])
        idx = bisect_right(known_index.get((ticker, metric), []), decision) - 1
        return rows[idx] if idx >= 0 else None

    executions: list[tuple[date, list[str]]] = []
    audit: list[dict] = []
    for decision in _decision_dates(calendar, rebalance):
        later = [d for d in calendar if d > decision]
        if not later:
            continue
        execution = later[0]
        selected_rows: list[tuple[str, float, date]] = []
        excluded = {"sin_dato": 0, "caduco": 0, "sin_precio": 0, "no_cumple": 0}
        for ticker in tickers:
            values: dict[str, Observation] = {}
            state = None
            for metric in metrics_needed:
                obs = latest(ticker, metric, decision)
                if obs is None:
                    state = "sin_dato"
                    break
                if decision - obs.known_at > timedelta(days=MAX_STALE_DAYS):
                    state = "caduco"
                    break
                values[metric] = obs
            if state:
                excluded[state] += 1
                continue
            if not all(
                _COMPARATORS[c.operator](values[c.metric].value, c.threshold)
                for c in criteria
            ):
                excluded["no_cumple"] += 1
                continue
            price_series = series.get(ticker)
            if price_series is None or execution not in price_series.by_date:
                excluded["sin_precio"] += 1
                continue
            known_max = max(o.known_at for o in values.values())
            selected_rows.append(
                (ticker, values[ranking_metric].value, known_max)
            )
        selected_rows.sort(
            key=lambda row: row[1], reverse=ranking_direction == "desc"
        )
        chosen = selected_rows[:top_n]
        executions.append((execution, [t for t, _, _ in chosen]))
        audit.append(
            {
                "decision": decision.isoformat(),
                "ejecucion": execution.isoformat(),
                "candidatas": len(tickers),
                "cumplen": len(selected_rows),
                "excluidas": excluded,
                "seleccionadas": [
                    {
                        "ticker": t,
                        "ranking": value,
                        "conocido_desde": known.isoformat(),
                    }
                    for t, value, known in chosen
                ],
                # Prueba PIT del rebalanceo: nada usado se publicó después.
                "max_conocido_desde": (
                    max(k for _, _, k in chosen).isoformat() if chosen else None
                ),
            }
        )

    invested = [row for row in audit if row["seleccionadas"]]
    if len(executions) < 2 or not invested:
        return _insuficiente(
            supuestos,
            avisos,
            "Ningún rebalanceo encontró empresas que cumplieran el filtro con "
            "dato publicado a tiempo y precio de ejecución.",
            audit=audit,
        )

    rate = (commission_bps + slippage_bps) / 10_000.0
    try:
        net = _simulate(calendar, series, executions, rate)
        gross = _simulate(calendar, series, executions, 0.0)
    except _UnverifiedClose as gap:
        day = gap.day.isoformat()
        tickers = ", ".join(gap.tickers)
        if gap.final:
            reason = f"Rentabilidad no verificable: falta cierre final de {tickers} el {day}."
            completed_audit = audit
        else:
            reason = (f"Rentabilidad no verificable: falta un precio de esa sesión para {tickers} el {day}; "
                      "el rebalanceo no se ejecutó.")
            completed_audit = [row for row in audit if row["ejecucion"] <= day]
            completed_audit[-1].update(ejecutado=False, sin_cierre_de_ejecucion=gap.tickers)
        return _insuficiente(supuestos, avisos, reason, audit=completed_audit)
    for row, period in zip(audit, net["periods"], strict=True):
        row["rotacion"] = period["rotacion"]
        row["coste"] = period["coste"]

    first_exec = executions[0][0]
    bench_curve: list[tuple[date, float]] = []
    bench_entry = bench.last_on_or_before(first_exec)
    if bench_entry:
        qty = INITIAL_CAPITAL * (1.0 - rate) / bench_entry
        bench_curve = [
            (day, qty * price)
            for day, price in zip(bench.dates, bench.prices, strict=True)
            if day >= first_exec
        ]
    else:
        avisos.append(
            f"Sin precio de {benchmark_name} en la primera ejecución: "
            "comparación con benchmark no disponible."
        )

    net_m, gross_m, bench_m = (
        _metrics(net["curve"], INITIAL_CAPITAL),
        _metrics(gross["curve"], INITIAL_CAPITAL),
        _metrics(bench_curve, INITIAL_CAPITAL),
    )
    years = max((calendar[-1] - first_exec).days / 365.25, 1e-9)
    # Periodos entre ejecuciones: ¿cuántas veces ganó al benchmark?
    hits = periods_compared = 0
    if bench_curve:
        marks = [row["ejecucion"] for row in audit] + [calendar[-1].isoformat()]
        net_by_date = dict(net["curve"])
        for start_s, end_s in zip(marks, marks[1:], strict=False):
            start, end = date.fromisoformat(start_s), date.fromisoformat(end_s)
            if start == end or start not in net_by_date or end not in net_by_date:
                continue
            bench_start = bench.last_on_or_before(start)
            bench_end = bench.last_on_or_before(end)
            if not bench_start or not bench_end or net_by_date[start] <= 0:
                continue
            periods_compared += 1
            if net_by_date[end] / net_by_date[start] > bench_end / bench_start:
                hits += 1

    gross_by_date, bench_by_day = dict(gross["curve"]), dict(bench_curve)
    curve_out = [
        {
            "fecha": day.isoformat(),
            "neto": round(value, 4),
            "bruto": round(gross_by_date.get(day, value), 4),
            "benchmark": round(bench_by_day[day], 4) if day in bench_by_day else None,
        }
        for day, value in net["curve"]
    ]
    return {
        "estado": "ok",
        "inicio": first_exec.isoformat(),
        "fin": calendar[-1].isoformat(),
        "supuestos": supuestos,
        "avisos": avisos,
        "neto": net_m,
        "bruto": gross_m,
        "benchmark": bench_m,
        "exceso_cagr": (
            net_m["cagr"] - bench_m["cagr"]
            if net_m and bench_m and net_m["cagr"] is not None and bench_m["cagr"] is not None
            else None
        ),
        "costes_totales": net["costes_totales"],
        "rotacion_anual": net["rotacion_total"] / years,
        "periodos_ganados": hits,
        "periodos_comparados": periods_compared,
        "rebalanceos": audit,
        "curva": curve_out,
    }


def _insuficiente(supuestos: dict, avisos: list[str], motivo: str, audit=None) -> dict:
    return {
        "estado": "insuficiente",
        "motivo": motivo,
        "inicio": None,
        "fin": None,
        "supuestos": supuestos,
        "avisos": avisos,
        "neto": None,
        "bruto": None,
        "benchmark": None,
        "exceso_cagr": None,
        "costes_totales": None,
        "rotacion_anual": None,
        "periodos_ganados": 0,
        "periodos_comparados": 0,
        "rebalanceos": audit or [],
        "curva": [],
    }
