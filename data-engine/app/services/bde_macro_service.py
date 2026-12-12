"""Macro de España del Banco de España para el Cerebro (tras flag apagado).

Cumple el contrato del registro macro (``macro_source_registry``): cada
indicador lleva fuente, periodo, estado y aviso literal; sin dato o con el
flag apagado no se muestra ninguna cifra y se dice por qué. Ámbito solo
«cerebro»: el pack de evidencia de tesis no cambia.

El euríbor NO entra aquí aunque se active el flag general: su redistribución
comercial vía BdE no está acreditada y vive tras su propio flag de licencia
en el conector. El FX EUR/USD se declara espejo del BCE, no testigo libre.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.services.connectors.bde import (
    BdeClient,
    BdeDisabled,
    BdeError,
    bde_enabled,
    spec_for,
)

FUENTE = "Banco de España"
FUENTE_URL = "https://www.bde.es/webbe/es/estadisticas/recursos/api-estadisticas-bde.html"
# Series que nutren macro/Cerebro/escenarios sin el euríbor segregado.
SERIES_IDS = ("deuda_pde_pib", "deficit_pib", "bono_es_10a", "fx_eur_usd")


def _base(series_id: str) -> dict[str, Any]:
    spec = spec_for(series_id)
    return {
        "id": f"bde_{spec.id}",
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "tipo": {"D": "diaria", "M": "mensual", "Q": "trimestral", "A": "anual"}[spec.frecuencia],
        "valor": None,
        "periodo": None,
        # Procedencia completa: origen real, licencia y espejo si lo hay.
        "origen": spec.origen,
        "licencia": spec.licencia,
        "espejo_de": spec.espejo_de,
        "serie": spec.code,
    }


def _unavailable(series_id: str, aviso: str) -> dict[str, Any]:
    return {**_base(series_id), "estado": "no_disponible", "aviso": aviso}


async def get_bde_indicators(client: BdeClient | None = None) -> dict[str, Any]:
    if not bde_enabled():
        aviso = (
            "Banco de España apagado por flag (GERARAI_BDE_MACRO_ENABLED): "
            "no se consulta la red ni se muestra ninguna cifra."
        )
        return {"status": "unavailable", "indicators": [_unavailable(sid, aviso) for sid in SERIES_IDS]}
    client = client or BdeClient()
    try:
        # El cliente es síncrono (urllib); fuera del event loop.
        latest = await asyncio.to_thread(client.latest, SERIES_IDS)
    except BdeDisabled as exc:
        return {
            "status": "unavailable",
            "indicators": [_unavailable(sid, str(exc)) for sid in SERIES_IDS],
        }
    except BdeError:
        aviso = "El Banco de España no responde ahora mismo. No se muestra ninguna cifra."
        return {"status": "unavailable", "indicators": [_unavailable(sid, aviso) for sid in SERIES_IDS]}
    indicators: list[dict[str, Any]] = []
    for sid in SERIES_IDS:
        series = latest[sid]
        point = series.latest
        if point is None or point.value is None:
            indicators.append(
                {
                    **_base(sid),
                    "estado": "sin_datos",
                    "aviso": "El Banco de España no publica valor para esta serie. No se muestra ninguna cifra.",
                    "vintage": series.vintage,
                }
            )
            continue
        aviso = None
        if series.spec.espejo_de:
            aviso = (
                f"Serie republicada por el BdE desde {series.spec.espejo_de}: "
                "no es un testigo independiente de esa fuente."
            )
        indicators.append(
            {
                **_base(sid),
                "valor": point.value,
                "periodo": point.period,
                "estado": "ok",
                "aviso": aviso,
                "vintage": series.vintage,
            }
        )
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = "ok" if shown == len(indicators) else ("unavailable" if shown == 0 else "partial")
    return {"status": status, "indicators": indicators}
