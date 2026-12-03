"""Umbrales de plausibilidad por métrica para el screener.

Un valor que supera el umbral de su métrica NO se oculta ni deja de cumplir
el criterio: la fila sigue saliendo y el criterio sigue pasando, pero se
marca ``extraordinary`` para que la UI lo etiquete como «valor
extraordinario» y nadie lo lea como el nivel recurrente del negocio. Casos
del QA (3-dic-2026): AIV margen neto 395,10 %, AIV rentabilidad por
dividendo (12m) 200,73 %, ABCL crecimiento de ingresos 160,56 % — venta de
activos, yield por desplome del precio o base mínima, no recurrencia.

Solo aplica cuando el lado izquierdo del criterio es una métrica simple
(clave del registro); una fórmula compuesta nunca coincide con una clave y
no se marca. Ratios en decimal, como ``ROIC_MAX_RELIABLE_ABS`` (0,25 = 25 %).
Umbrales (criterio documentado en cada grupo):

- Márgenes (gross/operating/net/fcf) en 1,0: un margen >100 % es partida
  extraordinaria o dato roto; el propio metric_calculation_service documenta
  un net_margin del 834 % compuesto por periodos solapados.
- dividend_yield_ttm en 0,25: por encima del 25 % el «yield» es desplome del
  precio o dividendo extraordinario (p. ej. venta de activos de un REIT),
  nunca una rentabilidad recurrente.
- revenue_growth en 3,0: un crecimiento interanual >300 % viene de
  adquisición, cambio de perímetro o base mínima. El 160 % de ABCL queda
  dentro: crecimiento alto pero plausible post-aprobación.
- roe en 1,0 y roa en 0,5: un ROE >100 % suele ser equity mínimo o negativo
  distorsionando el ratio; un ROA >50 % no es sostenible como nivel.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

PLAUSIBILITY_LIMITS: dict[str, Decimal] = {
    "gross_margin": Decimal("1"),
    "operating_margin": Decimal("1"),
    "net_margin": Decimal("1"),
    "fcf_margin": Decimal("1"),
    "dividend_yield_ttm": Decimal("0.25"),
    "revenue_growth": Decimal("3"),
    "roe": Decimal("1"),
    "roa": Decimal("0.5"),
}


def is_extraordinary(metric: str, value: object) -> bool:
    """True si |value| supera el umbral de plausibilidad de la métrica."""
    limit = PLAUSIBILITY_LIMITS.get(metric)
    if limit is None:
        return False
    try:
        return abs(Decimal(str(value))) > limit
    except (InvalidOperation, ValueError, TypeError):
        return False
