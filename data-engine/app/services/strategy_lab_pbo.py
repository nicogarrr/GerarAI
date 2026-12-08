"""PBO (probabilidad de sobreajuste del backtest) y simulaciones de ruido del Laboratorio. Puro (sin BD ni red).

* ``pbo_cscv``: validacion cruzada combinatoria simetrica (Bailey, Borwein, Lopez de Prado y Zhu).
  Parte el periodo comun en ``S`` bloques; en cada combinacion de ``S/2`` bloques elige la mejor
  estrategia en esa mitad (IS) y mira su puesto en la otra (OOS). PBO = fraccion de combinaciones en
  que ese puesto cae por debajo de la mediana (logit <= 0).
* ``noise_best_of_n``: cuanto Sharpe anual alcanza por azar la MEJOR de ``N`` series sin ventaja.
* ``bootstrap_sharpe_pvalue``: p-valor del Sharpe observado frente a remuestreos por bloques de la
  serie sin media (hipotesis nula: sin ventaja).

Declarado: los bloques son contiguos de igual tamano y se descarta el sobrante MAS ANTIGUO; las series
constantes se descartan con motivo; umbrales del veredicto sin calibrar; estrategias supuestas
independientes (correlacionadas, el PBO es optimista). Las simulaciones usan semilla fija: mismo
resultado con los mismos datos.
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from itertools import combinations
from statistics import median

from app.services.strategy_lab_engine import TRADING_DAYS
from app.services.strategy_lab_validation import MIN_SESSIONS, annual_sharpe

DEFAULT_BLOCKS = 16
MAX_BLOCKS = 20
MAX_COMBINATIONS = 3000
MIN_BLOCK_SESSIONS = 20
PBO_HIGH = 0.5  # sin calibrar
PBO_DOUBTFUL = 0.25  # sin calibrar
MAX_NOISE_WORK = 5_000_000  # n_sim * n_trials * n_obs: tope de CPU
BASE_WARNINGS = [
    "Umbrales del veredicto sin calibrar con datos.",
    "Supone estrategias independientes: con variantes correlacionadas el PBO es optimista.",
    "No prueba que la estrategia vaya a funcionar.",
]


def pbo_verdict(pbo: float | None) -> str:
    if pbo is None:
        return "no_calculable"
    if pbo >= PBO_HIGH:
        return "sobreajuste_probable"
    if pbo >= PBO_DOUBTFUL:
        return "dudoso"
    return "sin_senal_de_sobreajuste"


def _sharpe_from(count: int, total: float, squares: float) -> float | None:
    mean = total / count
    var = squares / count - mean * mean
    if var <= 1e-18:
        return None
    return mean / math.sqrt(var)


def pbo_cscv(trials: Mapping[str, Sequence[float]], *, n_blocks: int = DEFAULT_BLOCKS,
             max_combinations: int = MAX_COMBINATIONS, seed: int = 0) -> dict:
    """PBO de las series de retornos ``trials`` (todas de la misma longitud y fechas)."""
    if not isinstance(n_blocks, int) or isinstance(n_blocks, bool) or n_blocks < 4 or n_blocks % 2 \
            or n_blocks > MAX_BLOCKS:
        raise ValueError(f"n_blocks debe ser par y estar entre 4 y {MAX_BLOCKS}")
    if not isinstance(max_combinations, int) or isinstance(max_combinations, bool) or max_combinations < 1:
        raise ValueError("max_combinations debe ser un entero >= 1")
    lengths = {len(v) for v in trials.values()}
    if len(lengths) > 1:
        raise ValueError("Todas las series deben tener la misma longitud")
    for series in trials.values():
        if not all(math.isfinite(x) for x in series):
            raise ValueError("Los retornos deben ser finitos")
    length = lengths.pop() if lengths else 0
    size = length // n_blocks
    out: dict = {"metodo": "pbo_cscv_bailey_v1", "estado": "ok", "pbo": None, "veredicto": "no_calculable",
                 "n_estrategias": 0, "n_bloques": n_blocks, "sesiones_por_bloque": size,
                 "n_combinaciones": 0, "muestreado": False, "logit_mediana": None, "prob_perdida_oos": None,
                 "sharpe_is_medio": None, "sharpe_oos_medio": None, "descartadas": [],
                 "avisos": list(BASE_WARNINGS)}
    names: list[str] = []
    stats: list[list[tuple[int, float, float]]] = []
    for name, series in trials.items():
        blocks = []
        offset = length - size * n_blocks  # se descarta el sobrante mas antiguo
        for b in range(n_blocks):
            part = series[offset + b * size: offset + (b + 1) * size]
            blocks.append((size, sum(part), sum(x * x for x in part)))
        total = (size * n_blocks, sum(c[1] for c in blocks), sum(c[2] for c in blocks))
        if size and _sharpe_from(*total) is None:
            out["descartadas"].append({"estrategia": name, "motivo": "serie constante (sin varianza)"})
            continue
        names.append(name)
        stats.append(blocks)
    out["n_estrategias"] = len(names)
    if size < MIN_BLOCK_SESSIONS:
        out["estado"] = "muestra_insuficiente"
        return out
    if len(names) < 2:
        out["estado"] = "pruebas_insuficientes"
        out["avisos"].append("Hacen falta al menos 2 estrategias con varianza para calcular el PBO.")
        return out
    half = n_blocks // 2
    combos = list(combinations(range(n_blocks), half))
    if len(combos) > max_combinations:
        combos = random.Random(seed).sample(combos, max_combinations)
        out["muestreado"] = True
    n = len(names)
    logits: list[float] = []
    lost = 0
    is_best: list[float] = []
    oos_best: list[float] = []
    for combo in combos:
        chosen = set(combo)
        is_sh: list[float] = []
        oos_sh: list[float] = []
        for blocks in stats:
            ic = isum = isq = oc = osum = osq = 0
            for b, (c, s, q) in enumerate(blocks):
                if b in chosen:
                    ic, isum, isq = ic + c, isum + s, isq + q
                else:
                    oc, osum, osq = oc + c, osum + s, osq + q
            is_sh.append(_sharpe_from(ic, isum, isq) if ic else None)  # type: ignore[arg-type]
            oos_sh.append(_sharpe_from(oc, osum, osq) if oc else None)  # type: ignore[arg-type]
        valid = [k for k in range(n) if is_sh[k] is not None and oos_sh[k] is not None]
        if len(valid) < 2:
            continue
        best = max(valid, key=lambda k: (is_sh[k], -k))  # empate: el primero
        value = oos_sh[best]
        below = sum(1 for k in valid if oos_sh[k] < value)  # type: ignore[operator]
        ties = sum(1 for k in valid if oos_sh[k] == value) - 1  # type: ignore[operator]
        omega = (below + 1 + ties / 2) / (len(valid) + 1)
        logits.append(math.log(omega / (1 - omega)))
        lost += value < 0  # type: ignore[operator]
        is_best.append(is_sh[best])  # type: ignore[arg-type]
        oos_best.append(value)  # type: ignore[arg-type]
    if not logits:
        out["estado"] = "pruebas_insuficientes"
        return out
    pbo = sum(1 for lam in logits if lam <= 0) / len(logits)
    out.update(pbo=pbo, veredicto=pbo_verdict(pbo), n_combinaciones=len(logits), logit_mediana=median(logits),
               prob_perdida_oos=lost / len(logits), sharpe_is_medio=sum(is_best) / len(is_best),
               sharpe_oos_medio=sum(oos_best) / len(oos_best))
    return out


def _annual(returns: Sequence[float]) -> float | None:
    return annual_sharpe(returns)


def noise_best_of_n(n_obs: int, n_trials: int, observed_sharpe: float, *, n_sim: int = 500, seed: int = 0) -> dict:
    """Sharpe anual de la mejor de ``n_trials`` series gaussianas sin ventaja y p-valor de ``observed_sharpe``."""
    for name, value in (("n_obs", n_obs), ("n_trials", n_trials), ("n_sim", n_sim)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} debe ser un entero >= 1")
    if n_obs < MIN_SESSIONS:
        raise ValueError(f"n_obs debe ser >= {MIN_SESSIONS}")
    if not math.isfinite(observed_sharpe):
        raise ValueError("observed_sharpe debe ser finito")
    if n_sim * n_trials * n_obs > MAX_NOISE_WORK:
        raise ValueError("Simulacion demasiado grande: baja n_sim, n_trials o n_obs")
    rng = random.Random(seed)
    maxima: list[float] = []
    for _ in range(n_sim):
        best = -math.inf
        for _ in range(n_trials):
            sample = [rng.gauss(0.0, 1.0) for _ in range(n_obs)]
            sharpe = _annual(sample)
            if sharpe is not None and sharpe > best:
                best = sharpe
        maxima.append(best)
    maxima.sort()
    at_least = sum(1 for m in maxima if m >= observed_sharpe)
    return {"metodo": "ruido_mejor_de_n_v1", "n_obs": n_obs, "n_trials": n_trials, "n_sim": n_sim, "seed": seed,
            "sharpe_observado": observed_sharpe, "mediana_mejor": maxima[len(maxima) // 2],
            "p95_mejor": maxima[min(len(maxima) - 1, math.ceil(0.95 * len(maxima)) - 1)],
            "p_valor": (at_least + 1) / (n_sim + 1), "periodos_por_ano": TRADING_DAYS,
            "avisos": ["El azar solo: series gaussianas independientes sin ventaja; colas gruesas no modeladas."]}


def bootstrap_sharpe_pvalue(returns: Sequence[float], *, n_sim: int = 500, block: int = 10, seed: int = 0) -> dict:
    """p-valor del Sharpe anual observado frente a remuestreos por bloques (circulares) de la serie sin media."""
    if isinstance(n_sim, bool) or not isinstance(n_sim, int) or n_sim < 1 \
            or isinstance(block, bool) or not isinstance(block, int) or block < 1:
        raise ValueError("n_sim y block deben ser enteros >= 1")
    if not all(math.isfinite(x) for x in returns):
        raise ValueError("Los retornos deben ser finitos")
    n = len(returns)
    observed = _annual(returns)
    out: dict = {"metodo": "bootstrap_por_bloques_v1", "n_obs": n, "n_sim": n_sim, "block": block, "seed": seed,
                 "sharpe_observado": observed, "p_valor": None, "estado": "ok",
                 "avisos": ["Hipotesis nula: serie sin media; los bloques conservan la dependencia corta."]}
    if observed is None or block > n:
        out["estado"] = "muestra_insuficiente"
        return out
    if n_sim * n > MAX_NOISE_WORK:
        raise ValueError("Simulacion demasiado grande: baja n_sim o usa una serie mas corta")
    mean = sum(returns) / n
    centred = [x - mean for x in returns]
    rng = random.Random(seed)
    at_least = 0
    for _ in range(n_sim):
        sample: list[float] = []
        while len(sample) < n:
            start = rng.randrange(n)
            sample.extend(centred[(start + k) % n] for k in range(block))
        sharpe = _annual(sample[:n])
        at_least += sharpe is not None and sharpe >= observed
    out["p_valor"] = (at_least + 1) / (n_sim + 1)
    return out
