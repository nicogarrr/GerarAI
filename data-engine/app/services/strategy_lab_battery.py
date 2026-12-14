"""Bateria del Laboratorio: mide varias senales con walk-forward y DSR sobre los MISMOS datos. Puro (sin BD ni red).

Que hace: para cada senal (rejilla cerrada de parametros) simula con el motor de PR2 (costes 5+5 pb,
supuesto editable), optimiza SOLO en train, evalua en test (PR3) y deflacta el Sharpe OOS con el
contador de pruebas de TODA la bateria (PR4a). Una senal que no pasa se devuelve con su cifra: no se oculta.

Reglas de lectura:
* El contador ``n_trials`` suma las evaluaciones de TODAS las senales; medir mas senales baja el DSR de todas.
* El Sharpe de cada prueba para la varianza del DSR es el de cada miembro de la rejilla sobre los
  mismos tramos OOS de su senal; la varianza es la de todos los miembros juntos.
* Las reglas tecnicas usan los indicadores de ``technical_indicators`` sobre las ultimas
  ``TECH_WINDOW`` sesiones (la EMA/RSI de Wilder depende de la semilla: declarado).
* Los miembros descartados antes del walk-forward NO suman al contador; se listan en ``descartados``.
* La ruina se comprueba solo en el tramo de exploracion (el holdout no se mira).
* Se reserva el holdout (``HOLDOUT_SESSIONS``) y NO se destapa: el destapado exige registro persistente (PR 5).
* La serie tecnica se aplica al benchmark, no a cada valor: evita multiplicar pruebas.
* Umbrales y rejillas son constantes declaradas, no calibradas con datos.
* La trayectoria OOS es UNA cartera continua (v2): la seleccion de cada ventana usa solo su train,
  el cambio de variante se ejecuta al proximo cierre pagando los costes del motor y el primer
  retorno del tramo lo devenga la posicion anterior (o caja al inicio). La v1 concatenaba tramos
  de simulaciones independientes precalentadas: sus salidas historicas son un diagnostico no
  desplegable, NO_VERIFICADAS hasta recalculo (alcance aparte).
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import date

from app.services import strategy_lab_engine as engine
from app.services.sharpe_inference import sharpe_inference
from app.services.strategy_lab_overfitting import deflated_sharpe
from app.services.strategy_lab_validation import (
    DEFAULT_EMBARGO,
    DEFAULT_TEST,
    DEFAULT_TRAIN,
    GAP_WARN,
    HOLDOUT_SESSIONS,
    annual_sharpe,
    oos_stability,
    split_holdout,
    walk_forward,
)
from app.services.technical_indicators import closing_range, macd, rsi

TECH_WINDOW = 400
RANGE_SESSIONS = 252
BENCH = "BENCHMARK"
SIGNALS = ("momentum", "sma_cross", "rebalance", "macd", "rsi_reversion", "rango_52s")
NOT_INCLUDED = {
    "hmm_regimen": "No se mide hasta confirmar que su salida es causal (filtrado sin mirar adelante).",
    "13dg_form144_catalizadores_analistas_fcc": "Sin historial point-in-time propio: medirlas seria inventar.",
}
GRIDS: dict[str, list[dict[str, object]]] = {
    "momentum": [{"top_n": n} for n in (5, 10, 20)],
    "sma_cross": [{"fast": f, "slow": s} for f, s in ((20, 50), (50, 200), (10, 100))],
    "rebalance": [{"frequency": "mensual"}, {"frequency": "trimestral"}],
    "macd": [{"fast": 12, "slow": 26, "signal": 9}, {"fast": 8, "slow": 17, "signal": 9}],
    "rsi_reversion": [{"entry": 30, "exit": 50}, {"entry": 35, "exit": 55}],
    "rango_52s": [{"tolerance": 0.0}, {"tolerance": 0.05}],
}
BASE_WARNINGS = [
    "Resultado historico: no es una prediccion ni un consejo de inversion.",
    "Costes de 5 pb de comision y 5 pb de slippage: supuesto editable, no comision de broker.",
    "Sesgo de supervivencia posible: el universo actual puede omitir valores dados de baja.",
    "Umbrales del veredicto y de la brecha sin calibrar con datos.",
    "Holdout reservado y NO destapado: el destapado exige registro persistente.",
    "El contador de pruebas suma solo las evaluaciones del walk-forward: los miembros de la rejilla descartados "
    "antes (no operan, ruina en exploracion o parametros no validos) no suman, y quedan listados en 'descartados'.",
    "Trayectoria OOS continua: cada cambio de variante se ejecuta al proximo cierre con sus costes y el primer "
    "retorno del tramo lo devenga la posicion anterior. Las metricas de la version v1 (ventanas independientes "
    "precalentadas concatenadas) eran un diagnostico no desplegable y estan NO_VERIFICADAS hasta recalculo.",
]


def _window(row: Sequence[float | None], i: int, size: int) -> list[float] | None:
    part = row[max(0, i - size + 1): i + 1]
    return None if any(v is None for v in part) else [float(v) for v in part]  # type: ignore[arg-type]


def macd_targets(calendar: Sequence[date], row: Sequence[float | None], ticker: str, *, fast: int, slow: int,
                 signal: int) -> engine.Targets:
    """Invertido (100 %) si el histograma MACD al cierre de t es > 0; si no, caja."""
    targets: engine.Targets = {}
    for i in range(slow + signal - 2, len(calendar) - 1):
        closes = _window(row, i, min(TECH_WINDOW, i + 1))
        hist = macd(closes, fast, slow, signal).histogram if closes else None
        if hist is not None:
            targets[i] = {ticker: 1.0} if hist > 0 else {}
    return targets


def rsi_targets(calendar: Sequence[date], row: Sequence[float | None], ticker: str, *, entry: float,
                exit: float) -> engine.Targets:  # noqa: A002
    """Entra si RSI < entry; sale si RSI > exit; entre medias mantiene el estado."""
    if not entry < exit:
        raise ValueError("entry debe ser menor que exit")
    targets: engine.Targets = {}
    long = False
    for i in range(14, len(calendar) - 1):
        closes = _window(row, i, min(TECH_WINDOW, i + 1))
        value = rsi(closes) if closes else None
        if value is None:
            continue
        if not long and value < entry:
            long = True
        elif long and value > exit:
            long = False
        targets[i] = {ticker: 1.0} if long else {}
    return targets


def range_targets(calendar: Sequence[date], row: Sequence[float | None], ticker: str, *,
                  tolerance: float) -> engine.Targets:
    """Invertido si el cierre esta a menos de ``tolerance`` (fraccion) del maximo de 52 semanas."""
    if not 0 <= tolerance < 1:
        raise ValueError("tolerance debe estar en [0, 1)")
    targets: engine.Targets = {}
    for i in range(RANGE_SESSIONS - 1, len(calendar) - 1):
        closes = _window(row, i, RANGE_SESSIONS)
        rng = closing_range(closes) if closes else None
        if closes and rng is not None:
            targets[i] = {ticker: 1.0} if closes[-1] >= rng.high * (1 - tolerance) else {}
    return targets


def _targets(signal: str, params: Mapping[str, object], calendar: Sequence[date],
             matrix: Mapping[str, list[float | None]]) -> engine.Targets:
    bench = matrix.get(BENCH)
    if signal == "momentum":
        return engine.momentum_targets(calendar, {k: v for k, v in matrix.items() if k != BENCH},
                                       top_n=int(params["top_n"]))  # type: ignore[call-overload]
    if signal == "rebalance":
        return engine.rebalance_targets(calendar, {k: v for k, v in matrix.items() if k != BENCH},
                                        frequency=str(params["frequency"]))
    if bench is None:
        return {}
    if signal == "sma_cross":
        return engine.sma_targets(calendar, bench, BENCH, fast=int(params["fast"]),  # type: ignore[call-overload]
                                  slow=int(params["slow"]))  # type: ignore[call-overload]
    if signal == "macd":
        return macd_targets(calendar, bench, BENCH, fast=int(params["fast"]),  # type: ignore[call-overload]
                            slow=int(params["slow"]), signal=int(params["signal"]))  # type: ignore[call-overload]
    if signal == "rsi_reversion":
        return rsi_targets(calendar, bench, BENCH, entry=float(params["entry"]),  # type: ignore[arg-type]
                           exit=float(params["exit"]))  # type: ignore[arg-type]
    return range_targets(calendar, bench, BENCH, tolerance=float(params["tolerance"]))  # type: ignore[arg-type]


def _key(params: Mapping[str, object]) -> str:
    return json.dumps(dict(params), sort_keys=True)


def _sim_returns(calendar, matrix, targets, rate, holdout: int = 0) -> tuple[int, list[float]] | None:
    """(indice de arranque, retornos netos diarios desde ahi) o ``None`` si no opera o hay ruina.

    La ruina (equity <= 0) solo descarta si ocurre en el tramo de exploracion: el holdout no se mira.
    Tras una ruina dentro del holdout los retornos se rellenan con 0.0 (ese tramo no se usa).
    """
    if not targets:
        return None
    start = min(targets)
    limit = len(calendar) - 1 - holdout  # ultimo indice de equity del tramo de exploracion
    if limit <= start:
        return None
    equity = engine._simulate(calendar, matrix, targets, rate)["equity"]
    curve = equity[start:]
    if len(curve) < 2 or any(v <= 0 for v in curve[: limit - start + 1]):
        return None
    return start, [b / a - 1 if a > 0 else 0.0 for a, b in zip(curve, curve[1:], strict=False)]


def _per_period_sharpe(returns: Sequence[float]) -> float | None:
    if len(returns) < 2:
        return None
    return sharpe_inference(returns, frequency="daily", periods_per_year=engine.TRADING_DAYS,
                            risk_free_per_period=0.0, trials=None)["sharpe_per_period"]


def _continuous_oos(calendar, matrix, targets_por_miembro: Mapping[str, engine.Targets],
                    included: Sequence[dict], start: int, end: int, common: int,
                    rate: float) -> tuple[list[float], list[int]]:
    """Trayectoria OOS continua: una sola cartera sobre los tramos incluidos del walk-forward.

    La seleccion de cada ventana se conoce al cierre del ultimo dia de su train y el cambio de
    variante se ejecuta al proximo cierre (convencion del motor: la senal del dia i opera al
    cierre de i+1), pagando los costes del traspaso. El primer retorno de cada tramo lo devenga
    la posicion anterior (o caja en el arranque). Si la variante ganadora se repite, no se
    inyecta un rebalanceo artificial: la cartera derrapa y sigue las senales de la propia regla;
    una senal REAL de esa regla exactamente en el dia del borde siempre se respeta, incluida una
    salida explicita (objetivo vacio), que no es lo mismo que ausencia de senal.

    Politica de huecos explicita: la medicion cubre de forma CONTIGUA desde el primer tramo con
    seleccion valida hasta el final de la ultima ventana. Los tramos sin seleccion valida dentro
    de ese rango NO se saltan: el capital sigue expuesto con la cartera anterior y sus dias entran
    en las metricas (esconderlos maquillaria el resultado); se declaran en ``avisos``.

    Devuelve (retornos diarios, indices de cierre de cada retorno) del rango medido: ambas listas
    cubren exactamente las mismas fechas por construccion.
    """
    combined: engine.Targets = {}
    prev_key: str | None = None
    for rec in included:
        (s0, s1), key = rec["test"], _key(rec["parametros"])
        cal_ini, cal_fin = common + s0, common + s1  # la senal del dia i ejecuta en i+1
        if key != prev_key:
            latest = max((i for i in targets_por_miembro[key] if i <= cal_ini), default=None)
            if latest is not None:
                combined[cal_ini] = targets_por_miembro[key][latest]
        elif cal_ini in targets_por_miembro[key]:
            # Misma variante: una senal real en el dia del borde manda (tambien una salida
            # explicita); sin senal ese dia no se inyecta ningun rebalanceo.
            combined[cal_ini] = targets_por_miembro[key][cal_ini]
        for i in range(cal_ini + 1, cal_fin):
            if i in targets_por_miembro[key]:
                combined[i] = targets_por_miembro[key][i]
        prev_key = key
    equity = engine._simulate(calendar, matrix, combined, rate)["equity"]
    oos: list[float] = []
    idx: list[int] = []
    for k in range(start, end):  # rango contiguo: los tramos saltados con capital expuesto cuentan
        e = common + k  # movimiento e -> e+1, cerrado en el dia e+1
        oos.append(equity[e + 1] / equity[e] - 1 if equity[e] > 0 else 0.0)
        idx.append(e + 1)
    assert len(oos) == len(idx), "OOS y fechas del benchmark deben cubrir exactamente los mismos dias"
    return oos, idx


def _measure_signal(signal: str, calendar, matrix, rate, train: int, test: int, holdout: int) -> dict:
    grid = GRIDS[signal]
    out: dict = {"senal": signal, "rejilla": len(grid), "miembros_validos": 0, "descartados": [],
                 "estado": "ok", "walk_forward": None, "_members": [], "_oos_idx": [], "_oos": []}
    sims: dict[str, tuple[int, list[float]]] = {}
    targets_validos: dict[str, engine.Targets] = {}
    for params in grid:
        try:
            targets = _targets(signal, params, calendar, matrix)
            sim = _sim_returns(calendar, matrix, targets, rate, holdout)
        except (ValueError, KeyError) as exc:
            out["descartados"].append({"parametros": params, "motivo": f"parametros no validos: {exc}"})
            continue
        if sim is None:
            out["descartados"].append({"parametros": params, "motivo": "no llega a operar o ruina"})
        else:
            sims[_key(params)] = sim
            targets_validos[_key(params)] = targets
    valid = [p for p in grid if _key(p) in sims]
    out["miembros_validos"] = len(valid)
    if not valid:
        out["estado"] = "historia_insuficiente"
        return out
    common = max(sims[_key(p)][0] for p in valid)
    series = {k: v[1][common - v[0]:] for k, v in sims.items()}
    length = len(next(iter(series.values())))
    out["sesiones_serie"] = length
    if length <= holdout + 1:
        out["estado"] = "historia_insuficiente"
        return out
    explore, _ = split_holdout(length, holdout)
    result = walk_forward(valid, lambda p, lo, hi: series[_key(p)][lo:hi], explore, train=train, test=test,
                          # Embargo solo a escala real: en ventanas sinteticas cortas purgar
                          # 5 sesiones se come la ventana y cambia la semantica medida.
                          embargo=DEFAULT_EMBARGO if train >= 252 and test >= 63 else 0)
    result.pop("oos_retornos")  # tramos precalentados: solo seleccionan; no son la trayectoria OOS
    # Mascara de inclusion explicita: entra todo tramo que fue al OOS (motivo None), aunque su
    # Sharpe de test no este definido (tramo plano). El rango medido es contiguo: desde el primer
    # tramo incluido hasta el final de la ultima ventana; los tramos saltados dentro de el dejan
    # el capital expuesto y sus dias CUENTAN (declarado en avisos).
    ventanas = result["ventanas"]
    included = [rec for rec in ventanas if rec["motivo"] is None]
    if included:
        start, end = included[0]["test"][0], ventanas[-1]["test"][1]
        saltadas = [rec for rec in ventanas if rec["motivo"] is not None and rec["test"][0] >= start]
        if saltadas:
            result["avisos"].append(
                f"{len(saltadas)} tramo(s) sin seleccion valida dentro del rango OOS: el capital quedo "
                "expuesto con la cartera anterior y esos dias SI entran en las metricas.")
    else:
        start = end = 0
    oos, idx = _continuous_oos(calendar, matrix, targets_validos, included, start, end, common, rate)
    for rec in included:  # los Sharpe por tramo y el agregado describen la trayectoria continua
        lo, hi = rec["test"]
        rec["sharpe_test"] = annual_sharpe(oos[lo - start: hi - start])
    result["sesiones_oos"] = len(oos)
    result["estabilidad_oos"] = oos_stability(oos)
    result["sharpe_oos"] = annual_sharpe(oos)
    result["brecha"] = (result["sharpe_is"] - result["sharpe_oos"]
                        if result["sharpe_is"] is not None and result["sharpe_oos"] is not None else None)
    # El aviso de brecha se regenera con la cifra FINAL (la del walk-forward interno es obsoleta).
    result["avisos"] = [w for w in result["avisos"] if not w.startswith("Brecha grande")]
    if result["brecha"] is not None and result["brecha"] > GAP_WARN:
        result["avisos"].append(
            f"Brecha grande entre Sharpe dentro y fuera de muestra ({result['brecha']:.2f}): "
            "posible sobreajuste.")
    members = []
    for params in valid:
        sharpe = _per_period_sharpe(series[_key(params)][start:end])
        if sharpe is not None:
            members.append(sharpe)
    out.update(_members=members, _oos_idx=idx, _oos=oos, walk_forward=result)
    if not result["n_ventanas"] or not out["_oos"]:
        out["estado"] = "historia_insuficiente"
    return out


def run_battery(prices: engine.Prices, benchmark: Sequence[tuple[date, float]], *,
                costs: engine.CostAssumptions | None = None, train: int = DEFAULT_TRAIN, test: int = DEFAULT_TEST,
                holdout: int = HOLDOUT_SESSIONS, signals: Sequence[str] = SIGNALS) -> dict:
    """Mide ``signals`` y devuelve una fila por senal con Sharpe IS/OOS, DSR y la linea base del benchmark."""
    costs = costs or engine.CostAssumptions()
    unknown = [s for s in signals if s not in SIGNALS]
    if unknown:
        raise ValueError(f"Senal desconocida: {unknown[0]}")
    merged = {**{k: v for k, v in prices.items() if k != BENCH}, BENCH: list(benchmark)}
    calendar, matrix = engine.build_matrix(merged)
    if len(calendar) < 3 or not matrix:
        raise ValueError("Datos insuficientes para medir")
    # Comparacion con el benchmark SOLO sobre movimientos con observacion real en ambos extremos
    # (retorno directo entre precios reales, sin curva de equity ni arrastre): el benchmark puede
    # empezar mas tarde que el calendario y nada se exige en el primer dia del calendario.
    bench_precio = {d: p for d, p in ((d, engine._price(v)) for d, v in benchmark) if p is not None}
    rows = [_measure_signal(s, calendar, matrix, costs.rate, train, test, holdout) for s in signals]
    pooled = [m for r in rows for m in r["_members"]]
    trials = sum(r["walk_forward"]["pruebas"] for r in rows if r["walk_forward"])
    total = max(trials, len(pooled))
    for row in rows:
        row["dsr"] = None
        row["benchmark_sharpe_oos"] = None
        row["estrategia_sharpe_oos_pareada"] = None
        row["benchmark_dias_pareados"] = None
        wf = row["walk_forward"]
        if row["estado"] == "ok" and wf is not None:
            row["dsr"] = deflated_sharpe(row["_oos"], pooled, total)  # el DSR usa el OOS completo
            if bench_precio:
                pareados = [(k, bench_precio[calendar[i]] / bench_precio[calendar[i - 1]] - 1)
                            for k, i in enumerate(row["_oos_idx"])
                            if calendar[i - 1] in bench_precio and calendar[i] in bench_precio]
                row["benchmark_dias_pareados"] = len(pareados)
                # La comparacion es de A DOS lados sobre los mismos dias: si un lado no es
                # calculable (p. ej. serie plana), ninguno se muestra; la cobertura queda declarada.
                sharpe_bench = annual_sharpe([r for _, r in pareados])
                sharpe_estrategia = annual_sharpe([row["_oos"][k] for k, _ in pareados])
                if sharpe_bench is not None and sharpe_estrategia is not None:
                    row["benchmark_sharpe_oos"] = sharpe_bench
                    row["estrategia_sharpe_oos_pareada"] = sharpe_estrategia
            row["veredicto"] = row["dsr"]["veredicto"]
        else:
            row["veredicto"] = "no_calculable"
        for private in ("_members", "_oos_idx", "_oos"):
            row.pop(private)
    sessions = sorted(sum(1 for v in series if v is not None) for t, series in matrix.items() if t != BENCH)
    return {
        "metodo": "bateria_walk_forward_dsr_v2",
        "supuestos": {"comision_bps": costs.commission_bps, "slippage_bps": costs.slippage_bps,
                      "version": costs.version, "train": train, "test": test, "holdout": holdout},
        "cobertura": {"sesiones_calendario": len(calendar), "valores": len(sessions),
                      "sesiones_por_valor": {"min": sessions[0], "max": sessions[-1]} if sessions else None},
        "pruebas_totales": total,
        "senales": rows,
        "no_incluidas": dict(NOT_INCLUDED),
        "avisos": list(BASE_WARNINGS),
    }
