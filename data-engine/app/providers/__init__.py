"""Inventario central de proveedores y degradado explícito.

Auditoría 3 (2026-12-11), hueco P1 nº 7: no existía un registro único
proveedor → cuota → límite → TTL → fallback, y cada integración se
defendía sola con fallos silenciosos. Este paquete es ese registro.

Reúne en un solo sitio lo que hoy vive disperso en cuatro registros
parciales con claves distintas:

- ``app.services.data_source_health``: salud en vivo + circuit breaker
  (``health_key`` de cada ficha es su clave ahí; ``None`` = pendiente
  de alta en ese registro).
- ``app.services.macro_source_registry``: enrutado de fuentes macro del
  Cerebro + catálogo de licencias de fuentes sin clave.
- ``app.services.source_freshness_watchdog`` / ``data_health_service``:
  política de antigüedad por capa del panel de salud (precios 4 d,
  noticias 7 d, documentos 30 d, fundamentales 90 d).
- ``docs/AI_PROVIDER_STRATEGY.md``: cadena de fallback del LLM.

Reglas del inventario:

- Ninguna ficha inventa cifras: cuota o cadencia sin fuente en el repo
  se declara como «verificar» con dónde mirarlo, nunca como número.
- ``fallback_automatic=False`` salvo que exista código que EJECUTE el
  respaldo (mismo criterio que ``data_source_health``).
- ``if_down`` describe el comportamiento OBSERVADO o declarado, no el
  deseado: «sirve último dato bueno con su fecha» solo donde el código
  lo hace; en el resto, «respuesta vacía / sin cifra, con aviso».
"""

from __future__ import annotations

from app.providers.degradation import ProviderOutcome, ProviderStatus
from app.providers.registry import (
    PROVIDER_INVENTORY,
    ProviderCard,
    get_provider,
    providers_by_area,
    providers_without_fallback,
    providers_without_health_circuit,
)

__all__ = [
    "PROVIDER_INVENTORY",
    "ProviderCard",
    "ProviderOutcome",
    "ProviderStatus",
    "get_provider",
    "providers_by_area",
    "providers_without_fallback",
    "providers_without_health_circuit",
]
