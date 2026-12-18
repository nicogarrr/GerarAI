"""One ACT/365 XIRR contract for the portfolio headline and Intelligence."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from datetime import date
from typing import Literal

import pyxirr
from scipy.optimize import brentq

_LOW, _HIGH = -0.9999, 10.0
_LOG_LOW, _LOG_HIGH = math.log1p(_LOW), math.log1p(_HIGH)
# Bound derivative recursion on longer nonconventional histories. Conventional
# histories go through the linear/fast path regardless of size.
_MAX_COMPLEX_TERMS = 64
_MAX_COMPLEX_EVALUATION_TERMS = 80_000
_ZERO_TOLERANCE = 1e-13
XirrMethod = Literal["pyxirr", "isolated_xirr", "no_root", "multiple_roots", "unverified_roots"]
Terms = list[tuple[int, float]]


def _net_terms(cashflows: Sequence[tuple[date, float]]) -> Terms | None:
    by_day: dict[int, list[float]] = {}
    for day, amount in cashflows:
        if not math.isfinite(amount):
            return None
        by_day.setdefault(day.toordinal(), []).append(amount)
    try:
        return [(day, value) for day, parts in sorted(by_day.items()) if (value := math.fsum(parts))]
    except OverflowError:
        return None


def _sign_changes(terms: Terms) -> int:
    return sum((a < 0) != (b < 0) for (_, a), (_, b) in zip(terms, terms[1:]))


def _residual(terms: Terms, x: float) -> float:
    # Normalize and scale the exponential sum without changing its sign.
    last_exponent = -terms[-1][0] * x / 365.0
    shift = max(0.0, last_exponent)
    return math.fsum(
        value * math.exp(-day * x / 365.0 - shift)
        for day, value in terms
    )


def _normalize(terms: Terms) -> Terms:
    origin = terms[0][0]
    scale = max(abs(value) for _, value in terms)
    return [(day - origin, value / scale) for day, value in terms]


def _roots(terms: Terms, changes: int, charge: Callable[[int], None]) -> list[float] | None:
    """Isolate roots in log(1 + rate); None means the count is uncertified."""
    if not changes:
        return []
    terms = _normalize(terms)
    if any(not value for _, value in terms):
        return None
    extrema: list[float] = []
    if changes > 1:
        # Factoring the earliest discount term keeps the same roots and
        # makes one term constant. Between the derivative's roots the
        # resulting sum is monotone. Unlike a sampling grid, this cannot
        # miss two sign changes in the same sampling cell.
        derivative = [(day, -day * value) for day, value in terms[1:]]
        stationary = _roots(derivative, _sign_changes(derivative), charge)
        if stationary is None:
            return None
        extrema = [point for point in stationary if _LOG_LOW < point < _LOG_HIGH]

    points = [_LOG_LOW, *extrema, _LOG_HIGH]

    def residual(x: float) -> float:
        charge(len(terms))
        return _residual(terms, x)

    values = [residual(point) for point in points]
    if any(abs(value) <= _ZERO_TOLERANCE for value in values[1:-1]):
        # A tangent or near coincident crossings are too ill-conditioned
        # to certify as one economically meaningful annual rate.
        return None
    if changes > 1 and (abs(values[0]) <= _ZERO_TOLERANCE or abs(values[-1]) <= _ZERO_TOLERANCE):
        return None
    if values[0] == 0:
        return [points[0]]
    if values[-1] == 0:
        return [points[-1]]
    roots: list[float] = []
    for i, (left, right) in enumerate(zip(points, points[1:])):
        if (values[i] < 0) == (values[i + 1] < 0):
            continue
        try:
            roots.append(brentq(residual, left, right, xtol=1e-13, maxiter=80))
        except (RuntimeError, ValueError):
            return None
    return roots


def solve_xirr(cashflows: Sequence[tuple[date, float]]) -> tuple[float | None, XirrMethod]:
    """Publish a rate only if exactly one in the canonical interval is verified."""
    terms = _net_terms(cashflows)
    if terms is None:
        return None, "unverified_roots"
    changes = _sign_changes(terms)
    if not changes:
        return None, "no_root"
    if changes == 1:
        # Generalized Descartes: one sign change of net dated terms bounds
        # the number of positive discount-factor roots by one.
        try:
            rate = pyxirr.xirr(
                [date.fromordinal(day) for day, _ in terms],
                [value for _, value in terms],
                silent=True,
            )
        except (ArithmeticError, ValueError):
            rate = None
        if rate is not None and math.isfinite(rate) and _LOW <= rate <= _HIGH:
            if abs(_residual(_normalize(terms), math.log1p(rate))) <= 1e-10:
                return float(rate), "pyxirr"
    elif len(terms) > _MAX_COMPLEX_TERMS:
        return None, "unverified_roots"

    remaining = _MAX_COMPLEX_EVALUATION_TERMS

    class EvaluationLimit(Exception):
        pass

    def charge(size: int) -> None:
        nonlocal remaining
        if changes > 1:
            remaining -= size
            if remaining < 0:
                raise EvaluationLimit

    try:
        roots = _roots(terms, changes, charge)
    except EvaluationLimit:
        return None, "unverified_roots"
    if roots is None:
        return None, "unverified_roots"
    if len(roots) > 1:
        return None, "multiple_roots"
    return (math.expm1(roots[0]), "isolated_xirr") if roots else (None, "no_root")
