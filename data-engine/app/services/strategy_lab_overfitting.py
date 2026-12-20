"""Contador de pruebas y Deflated Sharpe Ratio (DSR) del Laboratorio. Puro (sin BD ni red).

Formulas (Bailey y Lopez de Prado), TODO por periodo (diario), misma frecuencia
en SR, SR0 y T:

* ``E[max]  = sqrt(V) * [(1-g) * Phi^-1(1 - 1/N) + g * Phi^-1(1 - 1/(N*e))]``
  con ``g`` = Euler-Mascheroni y ``V`` la varianza EMPIRICA (ddof=1) de los
  Sharpe por periodo de las N pruebas. ``N = 1`` da 0.
* ``PSR(SR0) = Phi((SR - SR0) * sqrt(T-1) / sqrt(1 - g3*SR + (g4-1)/4 * SR^2))``
  con ``g3`` asimetria, ``g4`` curtosis NO exceso (normal = 3).
* ``DSR = PSR(SR0)`` con ``SR0 = E[max]``.

La serie sobre la que se calcula es la OOS concatenada del walk-forward
(``walk_forward()["oos_retornos"]``), no el entrenamiento ni el holdout.
Supuestos: retornos aproximadamente estacionarios; pruebas tratadas como
independientes (con variantes correlacionadas el N efectivo es menor y el aviso
es conservador). Los umbrales del veredicto son constantes SIN calibrar.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import NormalDist

from app.services.sharpe_inference import MIN_OBSERVATIONS, sharpe_inference

EULER_GAMMA = 0.5772156649015329
DSR_OK = 0.95
DSR_DOUBTFUL = 0.5
# La CDF normal satura a 0.0/1.0 en float para |z| grande: un DSR de
# exactamente 1 se leia como certeza. La probabilidad estimada nunca es
# 0 ni 1; se acota a la precision que se muestra (4 decimales).
DSR_MIN, DSR_MAX = 0.0001, 0.9999
_NORMAL = NormalDist()


class TrialCounter:
    """Pruebas hechas por familia de estrategia (en memoria; la persistencia llega con la API)."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    def add(self, family: str, n: int = 1) -> int:
        if not family or isinstance(n, bool) or not isinstance(n, int) or n < 1:
            raise ValueError("family no puede estar vacia y n debe ser un entero >= 1")
        self._counts[family] = self._counts.get(family, 0) + n
        return self._counts[family]

    def count(self, family: str) -> int:
        return self._counts.get(family, 0)

    @property
    def total(self) -> int:
        return sum(self._counts.values())


def expected_max_sharpe(n_trials: int, sharpe_variance: float) -> float:
    """Sharpe maximo esperado por puro azar entre ``n_trials`` pruebas independientes."""
    if isinstance(n_trials, bool) or not isinstance(n_trials, int) or n_trials < 1:
        raise ValueError("n_trials debe ser un entero >= 1")
    if not math.isfinite(sharpe_variance) or sharpe_variance < 0:
        raise ValueError("sharpe_variance debe ser finita y >= 0")
    if n_trials == 1:
        return 0.0
    quantile = (1 - EULER_GAMMA) * _NORMAL.inv_cdf(1 - 1 / n_trials) \
        + EULER_GAMMA * _NORMAL.inv_cdf(1 - 1 / (n_trials * math.e))
    return math.sqrt(sharpe_variance) * quantile


def probabilistic_sharpe(sr: float, sr0: float, n_obs: int, skew: float, kurtosis: float) -> float | None:
    """PSR(SR0). ``None`` si la formula no esta definida (T < 2 o raiz de un valor <= 0)."""
    if n_obs < 2:
        return None
    radicand = 1 - skew * sr + (kurtosis - 1) / 4 * sr * sr
    if not math.isfinite(radicand) or radicand <= 0:
        return None
    return _NORMAL.cdf((sr - sr0) * math.sqrt(n_obs - 1) / math.sqrt(radicand))


def _moments(returns: Sequence[float]) -> tuple[float, float]:
    """Asimetria y curtosis NO exceso (momentos poblacionales)."""
    n = len(returns)
    mean = sum(returns) / n
    m2 = sum((x - mean) ** 2 for x in returns) / n
    m3 = sum((x - mean) ** 3 for x in returns) / n
    m4 = sum((x - mean) ** 4 for x in returns) / n
    return m3 / m2 ** 1.5, m4 / m2 ** 2


def verdict(dsr: float | None) -> str:
    if dsr is None:
        return "no_calculable"
    if dsr >= DSR_OK:
        return "sin_senal_de_overfitting_detectada"
    if dsr >= DSR_DOUBTFUL:
        return "dudoso"
    return "probablemente_ajustado_al_pasado"


def deflated_sharpe(returns: Sequence[float], trial_sharpes: Sequence[float], n_trials: int | None = None) -> dict:
    """DSR de la serie OOS ``returns`` dado el Sharpe por periodo de cada prueba hecha.

    ``n_trials`` (>= len(trial_sharpes)) es el contador total, incluidas las pruebas
    de la optimizacion walk-forward; por defecto len(trial_sharpes).
    """
    sharpes = list(trial_sharpes)
    if not all(math.isfinite(s) for s in sharpes):
        raise ValueError("Los Sharpe de las pruebas deben ser finitos")
    trials = len(sharpes) if n_trials is None else n_trials
    if isinstance(trials, bool) or not isinstance(trials, int) or trials < max(len(sharpes), 1):
        raise ValueError("n_trials debe ser un entero >= al numero de Sharpe de pruebas aportados")
    inference = sharpe_inference(returns, frequency="daily", periods_per_year=252, risk_free_per_period=0.0,
                                 trials=trials)
    out: dict = {"metodo": "dsr_bailey_lopez_de_prado_v1", "n_trials": trials, "n_obs": len(returns),
                 "sr_periodo": inference["sharpe_per_period"], "sr0_periodo": None, "varianza_sharpes": None,
                 "asimetria": None, "curtosis": None, "psr": None, "dsr": None, "veredicto": "no_calculable",
                 "estado": "ok", "inferencia": inference,
                 "avisos": ["Umbrales del veredicto sin calibrar con datos.",
                            "Supone pruebas independientes: con variantes correlacionadas el aviso es conservador.",
                            "No prueba que la estrategia vaya a funcionar."]}
    sr = inference["sharpe_per_period"]
    if sr is None or len(returns) < MIN_OBSERVATIONS:
        out["estado"] = "muestra_insuficiente"
        return out
    if len(sharpes) < 2:
        out["estado"] = "pruebas_insuficientes"
        out["avisos"].append("Hacen falta al menos 2 Sharpe de pruebas para estimar su varianza.")
        return out
    mean = sum(sharpes) / len(sharpes)
    variance = sum((s - mean) ** 2 for s in sharpes) / (len(sharpes) - 1)
    skew, kurt = _moments(returns)
    sr0 = expected_max_sharpe(trials, variance)
    psr = probabilistic_sharpe(sr, sr0, len(returns), skew, kurt)
    if psr is not None and not DSR_MIN <= psr <= DSR_MAX:
        psr = min(max(psr, DSR_MIN), DSR_MAX)
        out["avisos"].append(
            "DSR acotado a [0,0001, 0,9999]: es una probabilidad estimada, nunca certeza (ni 0 ni 1 exactos).")
    out.update(sr0_periodo=sr0, varianza_sharpes=variance, asimetria=skew, curtosis=kurt, psr=psr, dsr=psr,
               veredicto=verdict(psr))
    if psr is None:
        out["estado"] = "formula_no_definida"
    return out
