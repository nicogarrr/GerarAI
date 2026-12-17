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


def position_base_value(
    position: Any,
    base_currency: str | None = None,
    *,
    stored_base_currency: str | None = None,
) -> Decimal | None:
    """Valor en ``base_currency`` (por defecto, la base de la posicion).

    Con una base pedida distinta (el total de Inicio/Cartera, o euros para
    Hacienda), ``market_value_base`` solo vale si esta en esa misma divisa:
    si esta en otra, no se rotula como si fuera la pedida; se deriva del
    nativo cuando la posicion cotiza en la divisa pedida y, si no, es
    desconocido (``None``), nunca un importe en otra unidad.

    ``stored_base_currency`` declara en que divisa esta guardado
    ``market_value_base`` cuando la fila no lo lleva (snapshots diarios: la
    base vive en el snapshot padre, no en la fila de posicion).
    """
    if getattr(position, "valuation_hold_reason", None):
        return None
    stored_base = stored_base_currency or getattr(position, "base_currency", None) or "EUR"
    base = base_currency or stored_base
    base_major, base_divisor = normalize_currency(base)
    if base_major is None:
        return None
    stored_value = getattr(position, "market_value_base", None)
    if stored_value is not None:
        stored_major, stored_divisor = normalize_currency(stored_base)
        if stored_major == base_major:
            return Decimal(stored_value) * base_divisor / stored_divisor
    pos_major, pos_divisor = normalize_currency(getattr(position, "currency", None) or base)
    if pos_major is None or pos_major != base_major:
        return None
    native = getattr(position, "market_value_native", None)
    if native is None:
        native = getattr(position, "market_value", None)
        # _blank_valuation del ledger deja 0 en las columnas legacy no
        # anulables y NULL en ambos valores modernos. Una posición abierta
        # en ese estado no vale 0: no tiene una valoración. Un cero explícito
        # en market_value_native/base sigue siendo un valor conocido.
        if (native == 0 and stored_value is None and getattr(position, "market_price", None) == 0
                and getattr(position, "quantity", None)):
            return None
    if native is None:
        return None
    return Decimal(native) * base_divisor / pos_divisor


def gross_weight_pct(
    own_value: Decimal | float | None,
    all_values: Any,
) -> float | None:
    """Peso (%) de una posicion en el reparto de Cartera: base bruta.

    Misma cifra que el donut de Cartera, la ficha y la watchlist
    (``buildAllocationSlices`` en el frontend): denominador
    ``sum(abs(posicion))``, signo conservado —un corto pesa en
    negativo— y magnitudes que suman 100 %. Dividir por el total
    firmado daba una cifra rival (largo 150 + corto -50: 150 %/-50 %
    frente a 75 %/-25 % en Cartera) y con neto <= 0 ni siquiera
    habia peso. Denominador incompleto (algun valor desconocido) o
    bruto cero: ``None``, nunca un peso sobre una suma parcial.
    """
    if own_value is None:
        return None
    values = list(all_values)
    if not values or any(value is None for value in values):
        return None
    gross = sum((abs(Decimal(str(value))) for value in values), Decimal(0))
    return weight_pct_from_gross(own_value, gross)


def weight_pct_from_gross(own_value: Decimal | float, gross: Decimal) -> float | None:
    """Peso firmado sobre un bruto completo, ya agregado por el llamante."""
    if gross <= 0:
        return None
    return round(float(Decimal(str(own_value)) / gross * 100), 2)
