"""Valor de una posicion en su moneda base, o None si no se conoce.

``market_value`` es el valor en la moneda NATIVA de la posicion. Solo se puede
sumar o etiquetar en la moneda base cuando existe ``market_value_base`` o
cuando la posicion ya esta en la base. Un nativo en otra divisa sin tipo de
cambio, o una valoracion suspendida, es desconocido: nunca se mezcla con
valores en base ni se rotula con la moneda base.

Misma regla que Inicio/Cartera (``RiskService.dashboard``) e Inteligencia:
el cero nativo es un valor real y manda sobre un ``market_value`` viejo
(con ``or`` resucitaba euros de otra fecha); la comparacion con la base es
insensible a mayusculas (``eur`` es la base) y la subunidad de cotizacion
se convierte exacta (``GBp``/100 = GBP, sin tipo de cambio inventado),
conservando el codigo tal cual: un ``upper()`` convertiria peniques en
libras (x100).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.valuation.currency import normalize_currency


def position_base_value(position: Any) -> Decimal | None:
    if getattr(position, "valuation_hold_reason", None):
        return None
    if position.market_value_base is not None:
        return Decimal(position.market_value_base)
    base = position.base_currency or "EUR"
    pos_major, pos_divisor = normalize_currency(position.currency or base)
    base_major, base_divisor = normalize_currency(base)
    if pos_major is None or pos_major != base_major:
        return None
    native = getattr(position, "market_value_native", None)
    if native is None:
        native = position.market_value
    if native is None:
        return None
    return Decimal(native) * base_divisor / pos_divisor
