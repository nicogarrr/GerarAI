"""Dimensionamiento de posiciones por presupuesto de riesgo (risk parity).

Puro (sin BD, red ni LLM): recibe volatilidades, presupuestos de riesgo y,
opcionalmente, la matriz de correlaciones, y devuelve pesos cuya contribución
al riesgo total iguala el presupuesto pedido. Idea de dominio público (parity
de contribuciones de riesgo), código propio.

Definición: con pesos ``w`` y covarianzas ``Sigma``, la contribución de riesgo
de la posición i es ``RC_i = w_i * (Sigma @ w)_i / sigma_p`` y su fracción
``rc_i = RC_i / sigma_p``. El objetivo es ``rc_i = presupuesto_i`` para toda i
(presupuestos normalizados a 1). Se resuelve por iteración de punto fijo
amortiguada (paso 0,5 hacia ``b_i / (Sigma @ w)_i``, con reducción del paso si
el candidato sale del dominio de riesgo positivo), sin cortos.

Fail-closed (decisión de revisión independiente, 2026-12-14):

* Si la iteración no converge dentro de ``max_iter`` o el dominio se rompe a
  mitad (riesgo marginal no positivo), el resultado es ``sin datos`` con el
  motivo y SIN pesos: un reparto no convergido nunca se publica como
  disponible. Hay esquinas bien planteadas pero mal condicionadas para el
  punto fijo (presupuestos muy extremos con correlación negativa fuerte): se
  declaran, no se fuerza una solución.
* Los ``id`` duplicados son entrada inválida (ValueError): un duplicado
  sobrescribiría en silencio el reparto de otra posición.

Otras decisiones declaradas (todas en la salida):

* Sin correlaciones se asume correlación 0 entre posiciones (solución
  analítica ``w_i proporcional a sqrt(b_i) / vol_i``, de ``rc_i = w_i^2 vol_i^2 / sigma_p^2``); la suposición se declara.
* Una volatilidad ausente, no finita o no positiva EXCLUYE la posición y la
  exclusión se declara en ``excluded``: nunca se sustituye por una media.
* El tope por posición (``max_weight``) se aplica en bucle: se fija al tope
  toda posición que lo supere y se repite la paridad entre el resto hasta que
  ningún peso libre lo viole (la primera pasada puede dejar otra posición por
  encima: medido en revisión). La paridad con topes se resuelve sobre la
  covarianza COMPLETA con las topadas fijas: al converger, las contribuciones
  de riesgo de las posiciones libres (calculadas con la interacción de las
  topadas) mantienen la proporción de su presupuesto, y eso es exactamente
  lo que el criterio de convergencia exige; las topadas absorben lo que
  absorben y sus fracciones se muestran tal cual.
* No es una recomendación personalizada: es aritmética de riesgo sobre
  entradas aportadas. El aviso viaja en ``warnings``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

TOL = 1e-8
MAX_ITER = 500
MIN_POSITIONS = 2
_DAMPING = 0.5
_MAX_STEP_HALVINGS = 60

NOTICE_ES = (
    "Dimensionamiento por presupuesto de riesgo sobre entradas aportadas: "
    "no es una recomendación personalizada ni consejo de inversión."
)

BASE_WARNINGS = [
    NOTICE_ES,
    "Las volatilidades y correlaciones aportadas son estimaciones: el reparto cambia si cambian.",
    "La paridad de riesgo no promete rentabilidad: solo reparte la contribución al riesgo según el presupuesto.",
]


@dataclass(frozen=True)
class SizingInput:
    """Una posición candidata.

    ``volatility``: volatilidad anualizada en tanto por uno (> 0); ``None``
    o un valor inválido excluye la posición con el motivo declarado.
    ``budget``: fracción del presupuesto de riesgo; ``None`` reparte a partes
    iguales entre las posiciones incluidas.
    """

    id: str
    volatility: float | None
    budget: float | None = None


def _valid_positive(value: float | None) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0.0


def _check_correlations(corr: Any, n: int) -> np.ndarray:
    """Matriz validada (cuadrada, simétrica, diagonal 1, entradas en [-1, 1], semidefinida)."""
    m = np.asarray(corr, dtype=float)
    if m.shape != (n, n):
        raise ValueError(f"correlations debe ser {n}x{n}")
    if not np.isfinite(m).all():
        raise ValueError("correlations trae valores no finitos")
    if not np.allclose(m, m.T, atol=1e-9):
        raise ValueError("correlations no es simétrica")
    if not np.allclose(np.diag(m), 1.0, atol=1e-9):
        raise ValueError("la diagonal de correlations debe ser 1")
    if (np.abs(m) > 1.0 + 1e-9).any():
        raise ValueError("correlations fuera de [-1, 1]")
    if np.linalg.eigvalsh(m).min() < -1e-8:
        raise ValueError("correlations no es semidefinida positiva")
    return m


def _risk_contributions(cov: np.ndarray, w: np.ndarray) -> tuple[np.ndarray, float]:
    """Fracción de contribución de riesgo sobre la covarianza dada y volatilidad."""
    mrc = cov @ w
    var_p = float(w @ mrc)
    return w * mrc / var_p, math.sqrt(var_p)


def _erc_weights(
    cov: np.ndarray,
    budgets: np.ndarray,
    tol: float,
    max_iter: int,
    *,
    fixed: np.ndarray | None = None,
    fixed_value: float | None = None,
) -> tuple[np.ndarray | None, int, bool]:
    """Punto fijo amortiguado de paridad de riesgo sobre la covarianza completa.

    Con ``fixed`` (posiciones topadas a ``fixed_value``) solo iteran las
    libres, pero el riesgo marginal se calcula con TODA la covarianza, así la
    proporción de presupuesto que se cumple al converger es la de las
    contribuciones completas, no la de una submatriz aislada.

    ``(None, iteraciones, False)`` si el dominio de riesgo positivo se rompe;
    ``(w, max_iter, False)`` si no converge: el llamador decide el estado y
    nunca publica pesos no convergidos.
    """
    n = len(budgets)
    fixed = np.zeros(n, dtype=bool) if fixed is None else fixed
    free = ~fixed
    remainder = 1.0 - float(fixed_value) * float(fixed.sum()) if fixed.any() else 1.0
    # Arranque inversa-volatilidad (sin sesgo del presupuesto): un arranque
    # sesgado por presupuestos extremos puede salir del dominio con
    # correlaciones negativas (medido en revisión: 0,99/0,01 con corr -0,5).
    w = np.zeros(n)
    w[free] = 1.0 / np.sqrt(np.diag(cov)[free])
    w[free] = w[free] * (remainder / w[free].sum())
    if fixed.any():
        w[fixed] = fixed_value
    for iterations in range(1, max_iter + 1):
        mrc = cov @ w
        if (mrc <= 0.0).any() or not np.isfinite(mrc).all():
            return None, iterations, False
        target = w.copy()
        raw = budgets[free] / mrc[free]
        target[free] = raw * (remainder / raw.sum())
        alpha = _DAMPING  # sin amortiguar el punto fijo oscila en ciclos de 2
        accepted = None
        for _ in range(_MAX_STEP_HALVINGS):
            cand = w + alpha * (target - w)
            if (cand > 0.0).all():
                cm = cov @ cand
                if (cm > 0.0).all() and np.isfinite(cm).all() and float(cand @ cm) > 0.0:
                    accepted = cand
                    break
            alpha *= 0.5
        if accepted is None:
            return None, iterations, False
        w = accepted
        rc, _ = _risk_contributions(cov, w)
        if fixed.any():
            # Proporción del presupuesto entre libres, medida sobre las
            # contribuciones de la covarianza completa (topadas interactúan).
            err = float(np.abs(rc[free] / rc[free].sum() - budgets[free] / budgets[free].sum()).max())
        else:
            err = float(np.abs(rc - budgets).max())
        if err < tol:
            return w, iterations, True
    return w, max_iter, False


def size_positions(
    positions: list[SizingInput],
    *,
    correlations: Any | None = None,
    max_weight: float | None = None,
    tol: float = TOL,
    max_iter: int = MAX_ITER,
) -> dict[str, Any]:
    """Pesos por presupuesto de riesgo, con exclusiones y topes declarados."""
    if not isinstance(tol, (int, float)) or isinstance(tol, bool) or not 0.0 < tol < 1.0:
        raise ValueError("tol debe estar en (0, 1)")
    if type(max_iter) is not int or max_iter < 1:
        raise ValueError("max_iter debe ser un entero positivo")
    ids = [str(p.id) for p in positions]
    if len(set(ids)) != len(ids):
        raise ValueError("id de posición duplicado")
    if max_weight is not None:
        if not isinstance(max_weight, (int, float)) or isinstance(max_weight, bool) \
                or not math.isfinite(max_weight) or not 0.0 < max_weight <= 1.0:
            raise ValueError("max_weight debe estar en (0, 1]")
        if max_weight * len(positions) < 1.0:
            raise ValueError("max_weight incompatible con el número de posiciones")

    included: list[SizingInput] = []
    excluded: list[dict[str, str]] = []
    for pos in positions:
        if _valid_positive(pos.volatility):
            included.append(pos)
        else:
            excluded.append({"id": str(pos.id), "reason": "volatilidad ausente, no finita o no positiva"})
    if len(included) < MIN_POSITIONS:
        return {
            "status": "sin datos",
            "reason": f"menos de {MIN_POSITIONS} posiciones con volatilidad válida",
            "excluded": excluded,
            "warnings": list(BASE_WARNINGS),
        }
    if max_weight is not None and max_weight * len(included) < 1.0:
        return {
            "status": "sin datos",
            "reason": "max_weight incompatible con las posiciones válidas tras las exclusiones",
            "excluded": excluded,
            "warnings": list(BASE_WARNINGS),
        }

    budgets = np.array(
        [p.budget if _valid_positive(p.budget) else np.nan for p in included], dtype=float
    )
    if np.isnan(budgets).any():
        budgets = np.full(len(included), 1.0 / len(included))
        budget_note = "Presupuesto repartido a partes iguales (no aportado completo)."
    else:
        budgets = budgets / budgets.sum()
        budget_note = None

    assumptions: list[str] = []
    if correlations is None:
        assumptions.append("Correlaciones no aportadas: se asume correlación 0 entre posiciones.")
        corr = np.eye(len(included))
    else:
        corr = _check_correlations(correlations, len(included))
    vols = np.array([float(p.volatility) for p in included])
    cov = corr * np.outer(vols, vols)

    # Bucle de topes sobre la covarianza completa: fija al tope toda posición
    # que lo supere y repite la paridad entre el resto (con las topadas
    # interactuando) hasta que ningún peso libre lo viole.
    capped = np.zeros(len(included), dtype=bool)
    iterations = 0
    converged = False
    weights: np.ndarray | None = None
    while True:
        candidate, iterations, converged = _erc_weights(
            cov, budgets, tol, max_iter, fixed=capped, fixed_value=max_weight
        )
        if candidate is None or not converged:
            return {
                "status": "sin datos",
                "reason": (
                    "la iteración de paridad no convergió o el riesgo no fue computable "
                    f"en {iterations} pasos (tolerancia {tol:g}); no se publica un reparto no convergido"
                ),
                "excluded": excluded,
                "warnings": list(BASE_WARNINGS),
            }
        if max_weight is None or not (candidate[~capped] > max_weight + 1e-12).any():
            weights = candidate
            break
        capped |= candidate > max_weight + 1e-12
        if max_weight * float(capped.sum()) >= 1.0:
            raise ValueError("max_weight incompatible con el número de posiciones")

    # Contribuciones SIEMPRE sobre la covarianza completa.
    rc, portfolio_vol = _risk_contributions(cov, weights)
    if not math.isfinite(portfolio_vol) or portfolio_vol <= 0.0:
        return {
            "status": "sin datos",
            "reason": "riesgo de cartera no computable con las entradas dadas",
            "excluded": excluded,
            "warnings": list(BASE_WARNINGS),
        }
    cap_binds = [str(included[i].id) for i in np.flatnonzero(capped)]
    if cap_binds:
        assumptions.append(
            "Tope por posición activo: las posiciones topadas quedan fijadas al tope; entre las libres "
            "se cumple la proporción del presupuesto sobre las contribuciones de la covarianza completa "
            "(las topadas interactúan y absorben la fracción de riesgo que se muestra)."
        )

    result: dict[str, Any] = {
        "status": "disponible",
        # Precisión completa en la salida computacional: redondear aquí rompe
        # restricciones duras (un tope de 0,4000006 salía publicado como
        # 0,400001) y la suma de pesos (1,000001). El redondeo es de la UI.
        # El tope se garantiza salvo tolerancia de coma flotante (1e-12).
        "weights": {str(p.id): float(w) for p, w in zip(included, weights)},
        "risk_contributions": {str(p.id): float(c) for p, c in zip(included, rc)},
        "budgets": {str(p.id): float(b) for p, b in zip(included, budgets)},
        "portfolio_vol_annual": portfolio_vol,
        "converged": converged,
        "iterations": iterations,
        "cap_binds": cap_binds,
        "excluded": excluded,
        "assumptions": assumptions,
        "warnings": list(BASE_WARNINGS),
    }
    if budget_note:
        result["assumptions"].append(budget_note)
    return result
