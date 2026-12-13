"""Fiabilidad r18: el universo de comparables del monitor se cachea por tenant.

engine_peer_ratios escanea la ultima corrida de TODAS las empresas
(~0,3 s SQL en frio, ~1 s bajo carga) y el monitor lo pagaba en cada
peticion. Con tenant conocido se cachea 10 min en Redis; sin tenant no
se cachea nunca (clave compartida prohibida) y el resultado es el mismo.
"""

from __future__ import annotations

from app.core.cache import get_cache_stats, reset_cache_stats
from app.valuation.relative_rank import engine_peer_ratios
from tests.test_watchlist_relative_rank import _db_with_peers


def test_peer_ratios_without_tenant_bypasses_cache_but_computes():
    reset_cache_stats()
    db = _db_with_peers(40)
    ratios = engine_peer_ratios(db)
    assert len(ratios) == 40
    assert get_cache_stats()["peer_ratios"] == {
        "hits": 0, "misses": 0, "total": 0, "hit_rate": 0.0}
