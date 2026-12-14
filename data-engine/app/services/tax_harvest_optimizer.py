"""Optimizador de cosecha fiscal: que candidatos cubren la ganancia. Puro.

La cosecha existente ordena candidatos por minusvalia computable y suma el
total. Lo que faltaba: elegir el subconjunto que compensa la ganancia
compensable SIN sobre-cosechar (vender de mas bloquea recompras 2 meses y
genera perdida que caduca a los 4 ejercicios sin necesidad), priorizando
perdidas que caducan antes y dejando el exceso declarado como arrastre.

Seleccion voraz determinista: primero los candidatos cuya perdida caduca
antes (``expires_year`` menor; sin fecha, al final), dentro de cada grupo
los de mayor perdida computable; se para al cubrir el objetivo. Es una
heuristica declarada, no un optimo combinatorio ni una recomendacion de
venta: el borrador y los avisos de la cosecha siguen mandando.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any


def _dec(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal("0")


def optimize_harvest(
    candidates: list[dict[str, Any]],
    compensable_gains_eur: Decimal | float | None,
    *,
    expiring_carryforward_eur: Decimal | float | None = None,
) -> dict[str, Any]:
    """Subconjunto que cubre ``compensable_gains_eur`` sin sobre-cosechar.

    Cada candidato: {ticker, computable_loss_eur, expires_year?}. Devuelve
    seleccion, perdida seleccionada, exceso (arrastre a 4 ejercicios),
    ganancia sin cubrir y candidatos no necesarios este ejercicio.
    """
    if compensable_gains_eur is None:
        return {
            "available": False,
            "reason": "sin ganancia compensable conocida: no se optimiza a ciegas",
            "selected": [], "not_needed": [],
        }
    target = _dec(compensable_gains_eur)
    usable = [c for c in candidates if _dec(c.get("computable_loss_eur")) > 0]
    ordered = sorted(
        usable,
        key=lambda c: (
            c.get("expires_year") is None,
            c.get("expires_year") or 9999,
            -_dec(c.get("computable_loss_eur")),
            str(c.get("ticker") or ""),
        ),
    )
    selected: list[dict[str, Any]] = []
    covered = Decimal("0")
    for candidate in ordered:
        if covered >= target:
            break
        loss = _dec(candidate.get("computable_loss_eur"))
        selected.append(
            {
                "ticker": candidate.get("ticker"),
                "computable_loss_eur": float(loss),
                "expires_year": candidate.get("expires_year"),
                "covers_up_to_eur": float(min(covered + loss, target)) if target > 0 else 0.0,
            }
        )
        covered += loss
    selected_tickers = {item["ticker"] for item in selected}
    not_needed = [
        {"ticker": c.get("ticker"), "computable_loss_eur": float(_dec(c.get("computable_loss_eur")))}
        for c in ordered
        if c.get("ticker") not in selected_tickers
    ]
    excess = max(covered - target, Decimal("0"))
    uncovered = max(target - covered, Decimal("0"))
    expiring = _dec(expiring_carryforward_eur) if expiring_carryforward_eur is not None else None
    return {
        "available": True,
        "method": "voraz_caducidad_antes_mayor_perdida_sin_sobrecosechar",
        "target_compensable_eur": float(target),
        "selected": selected,
        "selected_loss_eur": float(covered),
        "excess_carryforward_eur": float(excess),
        "excess_note": (
            "El exceso no compensa este ejercicio: queda como perdida pendiente "
            "compensable en los 4 ejercicios siguientes (art. 49.1.b LIRPF)."
            if excess > 0 else None
        ),
        "uncovered_gains_eur": float(uncovered),
        "not_needed_this_year": not_needed,
        "expiring_carryforward_eur": float(expiring) if expiring is not None else None,
        "expiring_warning": (
            "Hay perdidas arrastradas que caducan este ejercicio: compensarlas "
            "manda sobre cosechar perdidas nuevas."
            if expiring is not None and expiring > 0 else None
        ),
    }
