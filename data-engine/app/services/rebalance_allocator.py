"""Asignador DCA hacia pesos objetivo: la aportación va primero al déficit.

Complementa, no sustituye, el reparto por nivel DCA
(``plan_contribution_split``) y las sugerencias de deriva con caja actual
(``drift_analysis``): aquí la pregunta es «con la cuota de este mes, ¿qué
compro para acercarme a los pesos objetivo sin vender nada?».

Regla (water-filling sobre el déficit tras la aportación):
- Valor deseado de cada objetivo = peso objetivo x (total actual + cuota).
  Si los objetivos suman menos del 100 %, el resto es caja objetivo y no
  se reparte.
- Déficit = max(0, deseado - valor actual). La cuota se reparte en
  proporción al déficit, sin pasar nunca del déficit de cada uno.
- Lo que sobre (cuota mayor que el déficit total, u objetivos que ya
  pesan de más) queda ``unallocated``: no se fuerza a comprar lo que ya
  está por encima del objetivo.
- ``min_trade``: asignaciones por debajo del mínimo del bróker se retiran
  y su importe se redistribuye entre las demás; si todas caen, todo queda
  sin asignar y se dice.

Solo compras con dinero nuevo: nunca sugiere vender (eso ya lo hace la
deriva, con su coste fiscal FIFO). Importes en la divisa base que pase el
llamante; este módulo no convierte divisas.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

_CENT = Decimal("0.01")


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def allocate_contribution_to_targets(
    items: Sequence[Mapping[str, Any]],
    *,
    current_total: Decimal,
    contribution: Decimal,
    min_trade: Decimal = Decimal("0"),
) -> dict[str, Any]:
    """Reparte ``contribution`` entre objetivos infraponderados.

    ``items``: [{label, current_value, target_pct}] en divisa base.
    ``current_total`` es el total de la cartera (posiciones + caja), que
    puede ser mayor que la suma de los objetivos por ticker.
    """
    contribution = max(contribution, Decimal("0"))
    total_after = current_total + contribution
    rows: list[dict[str, Any]] = []
    for item in items:
        current = _dec(item["current_value"])
        target_pct = _dec(item["target_pct"])
        desired = target_pct / Decimal(100) * total_after
        rows.append(
            {
                "label": str(item["label"]),
                "current_value": current,
                "target_pct": target_pct,
                "current_pct": (current / current_total * 100) if current_total > 0 else Decimal("0"),
                "deficit": max(Decimal("0"), desired - current),
                "amount": Decimal("0"),
            }
        )

    remaining = contribution
    active = [row for row in rows if row["deficit"] > 0]
    while remaining > 0 and active:
        total_deficit = sum(row["deficit"] - row["amount"] for row in active)
        if total_deficit <= 0:
            break
        spent = Decimal("0")
        for row in active:
            room = row["deficit"] - row["amount"]
            share = min(room, remaining * room / total_deficit)
            row["amount"] += share
            spent += share
        remaining -= spent
        active = [row for row in active if row["amount"] < row["deficit"]]
        if spent <= 0:
            break

    if min_trade > 0:
        # Retira asignaciones bajo el mínimo y redistribuye una vez entre
        # las que quedan, respetando su déficit.
        small = [row for row in rows if Decimal("0") < row["amount"] < min_trade]
        freed = sum(row["amount"] for row in small)
        for row in small:
            row["amount"] = Decimal("0")
        if freed > 0:
            receivers = [
                row for row in rows if row["amount"] >= min_trade and row["amount"] < row["deficit"]
            ]
            room_total = sum(row["deficit"] - row["amount"] for row in receivers)
            distributed = Decimal("0")
            for row in receivers:
                room = row["deficit"] - row["amount"]
                share = min(room, freed * room / room_total) if room_total > 0 else Decimal("0")
                row["amount"] += share
                distributed += share
            remaining += freed - distributed

    allocations = []
    for row in rows:
        amount = row["amount"].quantize(_CENT, rounding=ROUND_HALF_UP)
        if amount <= 0:
            continue
        allocations.append(
            {
                "label": row["label"],
                "amount_base": float(amount),
                "current_pct": float(row["current_pct"].quantize(_CENT, rounding=ROUND_HALF_UP)),
                "target_pct": float(row["target_pct"]),
                "deficit_base": float(row["deficit"].quantize(_CENT, rounding=ROUND_HALF_UP)),
            }
        )
    allocated = sum(_dec(a["amount_base"]) for a in allocations)
    return {
        "method": "contribution_deficit_waterfill_v1",
        "contribution_base": float(contribution.quantize(_CENT, rounding=ROUND_HALF_UP)),
        "allocations": allocations,
        "unallocated_base": float(
            max(Decimal("0"), contribution - allocated).quantize(_CENT, rounding=ROUND_HALF_UP)
        ),
        "min_trade_base": float(min_trade),
    }
