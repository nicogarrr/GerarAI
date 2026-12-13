"""Motor de backtest del Laboratorio: puro (sin BD ni red), con costes y sin lookahead.

Convenciones (todas declaradas en la salida):

* La señal del dia ``t`` usa solo precios con indice <= ``t``. La orden se
  ejecuta al CIERRE ajustado de ``t+1`` (no hay apertura en la serie).
* Costes: ``comision_bps + slippage_bps`` sobre el importe operado en cada
  ejecucion. NO son datos de mercado: son un SUPUESTO editable y etiquetado.
* Precios: ``adj_close``. Un valor sin precio ese dia no se rellena: conserva su
  valor y, pasadas ``MAX_STALE`` sesiones sin precio, se liquida a ese valor y
  se registra como evento.
* Caja sin rendimiento (tipo 0) y sin impuestos. Esto NO es consejo ni promesa.

La estimacion estadistica reutiliza ``sharpe_inference`` (con ``trials=None``:
sin numero de pruebas no hay afirmacion de validez).
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from statistics import pstdev
from typing import overload

from app.services.paper_cost_service import LABEL as ASSUMPTION_LABEL
from app.services.sharpe_inference import sharpe_inference

TRADING_DAYS = 252
MAX_STALE = 5
MOMENTUM_LOOKBACK = 252
MOMENTUM_SKIP = 21
DEFAULT_COMMISSION_BPS = 5.0
DEFAULT_SLIPPAGE_BPS = 5.0
TEMPLATES = ("momentum", "sma_cross", "rebalance")

Prices = Mapping[str, Sequence[tuple[date, float]]]
Targets = dict[int, dict[str, float]]


@dataclass(frozen=True)
class CostAssumptions:
    commission_bps: float = DEFAULT_COMMISSION_BPS
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS

    def __post_init__(self) -> None:
        for value in (self.commission_bps, self.slippage_bps):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) \
                    or not 0 <= value <= 1000:
                raise ValueError("Los costes deben ser números entre 0 y 1000 puntos básicos")

    @property
    def rate(self) -> float:
        return (self.commission_bps + self.slippage_bps) / 10000

    @property
    def version(self) -> str:
        return f"{ASSUMPTION_LABEL}-v1|comision_bps={self.commission_bps:g}|slippage_bps={self.slippage_bps:g}"


def _price(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def build_matrix(prices: Prices) -> tuple[list[date], dict[str, list[float | None]]]:
    """Calendario comun (union de fechas) y precio real por ticker; sin rellenar huecos."""
    calendar = sorted({d for series in prices.values() for d, _ in series})
    index = {d: i for i, d in enumerate(calendar)}
    matrix: dict[str, list[float | None]] = {}
    for ticker, series in prices.items():
        row: list[float | None] = [None] * len(calendar)
        for day, value in series:
            row[index[day]] = _price(value)
        if any(v is not None for v in row):
            matrix[ticker] = row
    return calendar, matrix


def month_end_indices(calendar: Sequence[date]) -> list[int]:
    """Ultima sesion de cada mes, salvo la ultima del calendario (no hay t+1)."""
    return [i for i in range(len(calendar) - 1)
            if (calendar[i].year, calendar[i].month) != (calendar[i + 1].year, calendar[i + 1].month)]


def quarter_end_indices(calendar: Sequence[date]) -> list[int]:
    return [i for i in month_end_indices(calendar) if calendar[i].month % 3 == 0]


def momentum_targets(calendar: Sequence[date], matrix: Mapping[str, list[float | None]], *, top_n: int,
                     lookback: int = MOMENTUM_LOOKBACK, skip: int = MOMENTUM_SKIP) -> Targets:
    """Momentum 12-1: p(t-skip)/p(t-lookback)-1; compra los ``top_n`` mejores a pesos iguales."""
    if top_n < 1 or not 0 <= skip < lookback:
        raise ValueError("top_n debe ser >= 1 y 0 <= skip < lookback")
    targets: Targets = {}
    for i in month_end_indices(calendar):
        if i - lookback < 0:
            continue
        scored = []
        for ticker, row in matrix.items():
            now, recent, old = row[i], row[i - skip], row[i - lookback]
            if now is not None and recent is not None and old is not None:
                scored.append((recent / old - 1, ticker))
        if not scored:
            continue
        scored.sort(key=lambda s: (-s[0], s[1]))
        chosen = [t for _, t in scored[:top_n]]
        targets[i] = {t: 1 / len(chosen) for t in chosen}
    return targets


def sma_targets(calendar: Sequence[date], row: Sequence[float | None], ticker: str, *, fast: int,
                slow: int) -> Targets:
    """Cruce de medias: invertido (100 %) si SMA rapida > SMA lenta al cierre de t; si no, caja."""
    if not 1 <= fast < slow:
        raise ValueError("fast debe ser >= 1 y menor que slow")
    targets: Targets = {}
    for i in range(slow - 1, len(calendar) - 1):
        window = row[i - slow + 1:i + 1]
        if any(v is None for v in window):
            continue
        fast_avg = sum(window[-fast:]) / fast  # type: ignore[arg-type]
        slow_avg = sum(window) / slow  # type: ignore[arg-type]
        targets[i] = {ticker: 1.0} if fast_avg > slow_avg else {}
    return targets


def rebalance_targets(calendar: Sequence[date], matrix: Mapping[str, list[float | None]], *,
                      frequency: str) -> Targets:
    """Igual ponderacion de los valores con precio ese dia, rebalanceada mensual o trimestralmente."""
    if frequency not in ("mensual", "trimestral"):
        raise ValueError("frequency debe ser 'mensual' o 'trimestral'")
    days = month_end_indices(calendar) if frequency == "mensual" else quarter_end_indices(calendar)
    targets: Targets = {}
    for i in days:
        live = sorted(t for t, row in matrix.items() if row[i] is not None)
        if live:
            targets[i] = {t: 1 / len(live) for t in live}
    return targets


def _simulate(calendar: Sequence[date], matrix: Mapping[str, list[float | None]], targets: Targets,
              rate: float) -> dict:
    n = len(calendar)
    cash = 1.0
    hold: dict[str, float] = {}
    last: dict[str, float] = {}
    stale: dict[str, int] = {}
    equity = [1.0]
    trades: list[tuple[int, float]] = []  # (indice, importe operado / valor de la cartera)
    costs = 0.0
    events: list[dict] = []
    for j in range(1, n):
        for ticker in list(hold):
            px = matrix[ticker][j]
            if px is None:
                stale[ticker] += 1
                if stale[ticker] > MAX_STALE:
                    cash += hold.pop(ticker)
                    events.append({"fecha": calendar[j].isoformat(), "ticker": ticker,
                                   "evento": f"sin precio más de {MAX_STALE} sesiones: liquidada a su último valor"})
            else:
                hold[ticker] *= px / last[ticker]
                last[ticker], stale[ticker] = px, 0
        target = targets.get(j - 1)
        if target is not None:
            stuck = {t: v for t, v in hold.items() if matrix[t][j] is None}
            free_value = cash + sum(hold.values()) - sum(stuck.values())
            weights = {t: w for t, w in target.items() if matrix[t][j] is not None and t not in stuck}
            current = {t: v for t, v in hold.items() if t not in stuck}
            traded = sum(abs(weights.get(t, 0.0) * free_value - current.get(t, 0.0))
                         for t in set(weights) | set(current))
            cost = rate * traded
            scale = (free_value - cost) / free_value if free_value > 0 else 0.0
            hold = dict(stuck)
            for ticker, weight in weights.items():
                hold[ticker] = weight * free_value * scale
                price_now = matrix[ticker][j]
                assert price_now is not None
                last[ticker], stale[ticker] = price_now, 0
            cash = (1 - sum(weights.values())) * free_value * scale
            costs += cost
            total_before = free_value + sum(stuck.values())
            trades.append((j, traded / total_before))  # el valor total es siempre > 0: escala >= 1 - 2*rate
        equity.append(cash + sum(hold.values()))
    return {"equity": equity, "trades": trades, "costs": costs, "events": events}


def _metrics(calendar: Sequence[date], equity: Sequence[float], start: int) -> dict:
    """Metricas desde ``start`` (indice de la base 1,0). Sin datos suficientes: ``None``, nunca 0."""
    curve = list(equity[start:])
    if any(v <= 0 for v in curve[1:]):
        # Ruina: sin retornos definidos; solo lo que se puede afirmar sin dividir por cero.
        return {"sesiones": len(curve) - 1, "retorno_total": curve[-1] / curve[0] - 1, "cagr": None,
                "volatilidad_anual": None, "sharpe_anual": None, "max_drawdown": -1.0}
    returns = [b / a - 1 for a, b in zip(curve, curve[1:], strict=False)]
    out: dict = {"sesiones": len(returns), "retorno_total": None, "cagr": None, "volatilidad_anual": None,
                 "sharpe_anual": None, "max_drawdown": None}
    if len(returns) < 2:
        return out
    # Con cualquier valor no finito en la curva, retorno y CAGR tampoco son
    # medibles (un nan intermedio dejaria extremos finitos y un 0.0 inventado):
    # None, como el resto de metricas.
    if all(math.isfinite(v) for v in curve):
        years = (calendar[start + len(returns)] - calendar[start]).days / 365.25
        ratio = curve[-1] / curve[0]
        total = ratio - 1
        out["retorno_total"] = total if math.isfinite(total) else None
        if years > 0 and math.isfinite(ratio):
            # Un tramo corto con un ratio enorme desborda float al anualizar:
            # el CAGR existe pero no es representable; None, nunca un 0 inventado
            # ni una excepcion.
            try:
                cagr = ratio ** (1 / years) - 1
            except OverflowError:
                cagr = None
            out["cagr"] = cagr if cagr is None or math.isfinite(cagr) else None
    # Retornos no finitos (equity desbordada a inf) o varianza no representable
    # en float: vol y Sharpe son None, nunca inf ni una excepcion interna de
    # statistics (pstdev no acepta inf/nan).
    sd: float | None = None
    if all(math.isfinite(r) for r in returns):
        try:
            sd = pstdev(returns)
        except (OverflowError, ValueError):
            sd = None
        if sd is not None and not math.isfinite(sd):
            sd = None
    if sd is not None and sd > 1e-12:
        vol = sd * math.sqrt(TRADING_DAYS)
        mean = sum(returns) / len(returns)
        if math.isfinite(vol) and math.isfinite(mean):
            out["volatilidad_anual"] = vol
            out["sharpe_anual"] = mean / sd * math.sqrt(TRADING_DAYS)
    # Con algun valor no finito en la curva el drawdown no es medible
    # (inf/inf = nan): None, nunca un 0 inventado.
    if all(math.isfinite(v) for v in curve):
        peak, worst = curve[0], 0.0
        for value in curve:
            peak = max(peak, value)
            worst = min(worst, value / peak - 1)
        out["max_drawdown"] = worst
    return out


@overload
def _round(obj: dict[str, object]) -> dict[str, object]: ...


@overload
def _round(obj: object) -> object: ...


def _round(obj):
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, dict):
        return {k: _round(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round(v) for v in obj]
    return obj


def _benchmark_equity(calendar: Sequence[date], series: Iterable[tuple[date, float]], start: int) -> list[float] | None:
    """Buy and hold del benchmark con el ultimo precio real conocido; ``None`` si no hay base."""
    by_date = {d: p for d, p in ((d, _price(v)) for d, v in series) if p is not None}
    known: list[float | None] = []
    carry: float | None = None
    for day in calendar:
        carry = by_date.get(day, carry)
        known.append(carry)
    base = known[start]
    if base is None:
        return None
    return [k / base for k in known[start:]]  # type: ignore[operator]  # tras la base el precio nunca es None


def run_strategy(template: str, params: Mapping[str, object], prices: Prices, benchmark: Sequence[tuple[date, float]],
                 costs: CostAssumptions | None = None) -> dict:
    """Ejecuta una plantilla cerrada y devuelve resultado bruto y neto, supuestos y avisos."""
    costs = costs or CostAssumptions()
    if template not in TEMPLATES:
        raise ValueError(f"Plantilla desconocida: {template}")
    calendar, matrix = build_matrix(prices)
    if len(calendar) < 3 or not matrix:
        raise ValueError("Datos insuficientes para ejecutar el backtest")
    if template == "sma_cross" and len(matrix) != 1:
        raise ValueError("sma_cross usa un solo ticker")
    builders: dict[str, Callable[[], Targets]] = {
        "momentum": lambda: momentum_targets(calendar, matrix, top_n=int(params.get("top_n", 10))),  # type: ignore[call-overload]
        "sma_cross": lambda: sma_targets(calendar, next(iter(matrix.values())), next(iter(matrix)),
                                         fast=int(params["fast"]), slow=int(params["slow"])),  # type: ignore[call-overload]
        "rebalance": lambda: rebalance_targets(calendar, matrix, frequency=str(params.get("frequency", "mensual"))),
    }
    targets = builders[template]()
    avisos = [
        "Resultado histórico: no es una predicción ni un consejo de inversión.",
        "Sin impuestos; caja sin rendimiento; ejecución al cierre ajustado del día siguiente a la señal.",
        "Costes por defecto de 5 pb de comisión y 5 pb de slippage: supuesto, no dato de mercado.",
        "Sesgo de supervivencia posible: el universo actual puede omitir valores dados de baja.",
    ]
    if not targets:
        return _empty(template, params, costs, avisos + ["Historia insuficiente: la estrategia no llegó a operar."])
    net = _simulate(calendar, matrix, targets, costs.rate)
    gross = _simulate(calendar, matrix, targets, 0.0)
    start = min(targets)
    returns = [b / a - 1 for a, b in zip(net["equity"][start:], net["equity"][start + 1:], strict=False)]
    years = max((calendar[-1] - calendar[start]).days / 365.25, 1e-9)
    bench = _benchmark_equity(calendar, benchmark, start)
    if bench is None:
        avisos.append("Sin precio del benchmark en la fecha de inicio: comparación no disponible.")
    rotacion = sum(t for _, t in net["trades"]) / years
    equilibrio, aviso_eq = _coste_equilibrio(_metrics(calendar, gross["equity"], start),
                                             _metrics(calendar[start:], bench, 0) if bench else None,
                                             rotacion)
    if aviso_eq:
        avisos.append(aviso_eq)
    return _round({
        "plantilla": template,
        "parametros": dict(params),
        "supuestos": {"etiqueta": ASSUMPTION_LABEL, "comision_bps": costs.commission_bps,
                      "slippage_bps": costs.slippage_bps, "version": costs.version},
        "inicio": calendar[start].isoformat(),
        "fin": calendar[-1].isoformat(),
        "bruto": _metrics(calendar, gross["equity"], start),
        "neto": _metrics(calendar, net["equity"], start),
        "benchmark": _metrics(calendar[start:], bench, 0) if bench else None,
        "costes_totales": net["costs"],
        "operaciones": len(net["trades"]),
        "rotacion_anual": rotacion,
        "coste_equilibrio_bp_lado": equilibrio,
        "inferencia_sharpe": sharpe_inference(returns, frequency="daily", periods_per_year=TRADING_DAYS,
                                              risk_free_per_period=0.0, trials=None),
        "eventos": net["events"],
        "avisos": avisos,
    })


def _coste_equilibrio(bruto: dict, benchmark: dict | None, rotacion_anual: float
                      ) -> tuple[float | None, str | None]:
    """Coste por lado (bp) al que el neto anual empataria al benchmark, con aproximacion lineal en el
    coste sobre el turnover real (el compounding es de segundo orden). El benchmark es comprar y
    mantener: sin turnover ni coste. None cuando no esta definido."""
    if benchmark is None or benchmark.get("cagr") is None or bruto.get("cagr") is None:
        return None, None  # la comparacion ya avisa por si misma
    if rotacion_anual <= 1e-12:
        return None, "Sin rotación: el coste de equilibrio no está definido (la estrategia apenas opera)."
    if bruto["cagr"] <= benchmark["cagr"]:
        return None, ("El bruto ya queda por debajo del benchmark: no hay coste de equilibrio positivo; "
                      "la ventaja no existe antes de costes.")
    return 10000 * (bruto["cagr"] - benchmark["cagr"]) / rotacion_anual, (
        "Coste de equilibrio: aproximación lineal sobre el turnover real; a mayor coste por lado que "
        "ese valor, el neto cae por debajo del benchmark.")


def _empty(template: str, params: Mapping[str, object], costs: CostAssumptions, avisos: list[str]) -> dict:
    return {"plantilla": template, "parametros": dict(params),
            "supuestos": {"etiqueta": ASSUMPTION_LABEL, "comision_bps": costs.commission_bps,
                          "slippage_bps": costs.slippage_bps, "version": costs.version},
            "inicio": None, "fin": None, "bruto": None, "neto": None, "benchmark": None,
            "costes_totales": None, "operaciones": 0, "rotacion_anual": None, "coste_equilibrio_bp_lado": None,
            "inferencia_sharpe": None, "eventos": [], "avisos": avisos}
