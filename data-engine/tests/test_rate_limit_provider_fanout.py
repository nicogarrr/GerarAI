"""Rutas que llaman a un proveedor externo (o al correo) en la propia peticion.

Carril rate-limit/abuso: el tier estandar (300/min por usuario) dejaba estas
rutas sin tope efectivo. Mediciones sobre el codigo:

- /api/companies/{ticker}/refresh/fmp: 5-6 llamadas FMP por refresh (income,
  balance, cash flow, ratios, profile, spot). El plan free de FMP son 250
  llamadas/DIA compartidas por TODOS los tenants (docstring de FMPClient):
  ~48 refreshes de un solo usuario agotan la cuota del dia.
- /refresh/sec, /refresh/yahoo-fundamentals, /refresh/wacc: SEC EDGAR,
  Yahoo y FRED+Yahoo inline, sin cooldown en la ruta ni en el servicio.
- /api/portfolio/refresh-quotes y /refresh-market: barrido del proveedor de
  precios por posicion o por el universo completo del tenant ("minutos"),
  inline y sin cooldown.
- /api/ownership/managers/sync: sync_all inline de 13F (hasta 40 periodos
  por gestor). /schedule-13dg/sync: escaneo SEC inline (acotado a tickers
  seguidos, pero sin tope).
- /api/companies/verify-identity: doble comprobacion SEC+Finnhub por llamada.
- /api/alerts/{alert_id}/dispatch: envia correo (Resend) y Telegram por cada
  POST, sin cooldown.

Vecinos que se quedan en standard a proposito: /managers/sync-async (solo
encola), /shorts/{ticker}/refresh (cooldown de 1h en short_positions_service),
/thesis/{ticker}/audio (guardia de una sintesis en curso por tesis),
/refresh/esef (snapshot local), y los refresh de calculo local (metrics,
peers, moat, graph).
"""

from __future__ import annotations

import pytest

from app.core.rate_limit import _tier_for

PROVIDER_FANOUT_ROUTES = [
    "/api/companies/AAPL/refresh/fmp",
    "/api/companies/AAPL/refresh/sec",
    "/api/companies/AAPL/refresh/yahoo-fundamentals",
    "/api/companies/AAPL/refresh/wacc",
    "/api/portfolio/refresh-quotes",
    "/api/portfolio/refresh-market",
    "/api/ownership/managers/sync",
    "/api/ownership/schedule-13dg/sync",
    "/api/companies/verify-identity",
    "/api/alerts/7/dispatch",
]


@pytest.mark.parametrize("path", PROVIDER_FANOUT_ROUTES)
def test_provider_fanout_routes_are_expensive(path: str) -> None:
    assert _tier_for(path) == "expensive"
    assert _tier_for(path + "/") == "expensive"


@pytest.mark.parametrize(
    "path",
    [
        # Solo encola el job; el tope del fan-out vive en el scheduler/job.
        "/api/ownership/managers/sync-async",
        # Cooldown propio de 1h en short_positions_service.refresh_shorts.
        "/api/data-health/shorts/AAPL/refresh",
        # Guardia propia: una sintesis en curso por tesis.
        "/api/thesis/AAPL/audio",
        # Snapshot ESEF local, sin llamada externa.
        "/api/companies/AAPL/refresh/esef",
        # Calculo local sobre datos ya ingeridos (sin proveedor en la peticion).
        "/api/companies/AAPL/metrics/refresh",
        "/api/companies/AAPL/peers/comparison/refresh",
        "/api/companies/AAPL/moat/refresh",
        "/api/thesis/AAPL/graph/refresh",
    ],
)
def test_guarded_or_local_neighbours_stay_standard(path: str) -> None:
    assert _tier_for(path) == "standard"
