"""Ambito declarado de cada productor de total de cartera (A24 datos).

Hoy conviven ambitos distintos bajo nombres parecidos (cableado total
equipo 2, reverificado en main 267d3090):

- RiskService.dashboard (Inicio/Cartera): TODAS las Position del tenant
  + caja de cuenta; total_value = RV + caja neta.
- PortfolioSnapshotService.capture (foto diaria): posiciones SOLO de la
  cartera predeterminada + caja de cuenta.
- CachedPortfolioValuationService: SOLO predeterminada y SIN caja, pero
  el campo se llama total_value.
- PortfolioWhatIfService / PortfolioIntelligenceService: todas las
  filas; inteligencia sin caja en el denominador de pesos.

La decision de ambito canonico unico es de producto y sigue pendiente;
este modulo no la impone ni cambia cifras. Tras el flag apagado
PORTFOLIO_SCOPE_DECLARATION_ENABLED, cada productor declara su ambito
en el payload para que UI/Cerebro rotulen en vez de comparar totales de
ambitos distintos como si fueran la misma cifra.
"""

from __future__ import annotations


def scope_declaration(
    *,
    positions: str,
    cash: str,
    portfolio_id: int | None = None,
) -> dict | None:
    """Declaracion de ambito si el flag esta encendido; None si apagado."""
    from app.core.config import get_settings

    if not get_settings().portfolio_scope_declaration_enabled:
        return None
    return {
        "positions": positions,  # all_tenant | default_portfolio
        "cash": cash,  # account_included | excluded
        "portfolio_id": portfolio_id,
        "canonical_scope_decided": False,
    }
