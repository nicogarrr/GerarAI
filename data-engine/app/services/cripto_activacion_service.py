"""Ciclo del escaner cripto (PR 11): fetch -> store -> scan -> paper -> alertas.

Un tick: para cada moneda del universo (8 con perpetuo, declarado) corre
``scan_coin`` (sondea, persiste lecturas, evalua y graba senales), y despues:
- abre paper trades de las senales NUEVAS del tick al precio VIVO de Kraken
  Ticker (una llamada para las 8), guardando la hora de lectura del precio
  (L1 de la auditoria: el cierre de la ultima vela cerrada es un precio de
  hace hasta 60 min, un fill imposible de obtener = sesgo de anticipacion);
- cierra por horizonte los que cumplieron 24 h (mismos precios vivos),
- emite las alertas in-app de las senales nuevas (dedup por fingerprint).

Sin precio vivo (Ticker caido) no se abre ni se cierra nada: nunca un precio
inventado ni rancio.

Todo es idempotente: repetir el tick con la misma lectura no duplica senales
(clave unica), ni paper trades (unique por signal_id), ni alertas (fingerprint).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cripto_signal import CriptoSignal
from app.services import cripto_alertas_service, cripto_paper_service
from app.services.connectors import cripto_spot as spot
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.cripto_derivados import CriptoDerivadosClient
from app.services.connectors.cripto_spot import CriptoSpotClient, CriptoSpotError
from app.services.cripto_scanner import scan_coin


async def ciclo_escaner(
    db: Session,
    tenant_id: int,
    client: CriptoDerivadosClient,
    now: datetime,
    spot_client: CriptoSpotClient | None = None,
) -> dict[str, Any]:
    """Un tick completo para un tenant. Devuelve el resumen medido del tick."""
    nuevas: list[CriptoSignal] = []
    for coin in spot.UNIVERSE:
        drafts = await scan_coin(db, tenant_id, coin, client, now)
        for d in drafts:
            row = db.execute(
                select(CriptoSignal).where(
                    CriptoSignal.tenant_id == tenant_id,
                    CriptoSignal.simbolo == d.simbolo,
                    CriptoSignal.tipo == d.tipo,
                    CriptoSignal.ts_dato_utc == d.ts_dato.astimezone(UTC).replace(tzinfo=None),
                )
            ).scalar_one_or_none()
            if row is not None:
                nuevas.append(row)
    # L1: fills al precio VIVO de Kraken Ticker (una llamada, las 8 monedas);
    # ``leido_precios`` es la hora de lectura y se guarda en cada trade. Si el
    # Ticker falla NO se abre ni se cierra nada este tick (sin precio inventado
    # ni rancio); el siguiente tick reintenta.
    spot_client = spot_client or CriptoSpotClient()
    try:
        quotes, leido_precios = await spot_client.kraken()
    except (CriptoSpotError, UpstreamRateLimited):
        quotes, leido_precios = {}, None
    precios = {simbolo: Decimal(str(q.precio)) for simbolo, q in quotes.items()}
    abiertos = 0
    if leido_precios is not None:
        for senal in nuevas:
            precio = precios.get(senal.simbolo)
            if precio is None:
                continue
            if cripto_paper_service.abrir_desde_senal(db, tenant_id, senal, precio, leido_precios) is not None:
                abiertos += 1
    cerrados = cripto_paper_service.cerrar_por_horizonte(db, tenant_id, precios, now)
    alertas, _ = cripto_alertas_service.emitir_alertas(db, tenant_id, nuevas, now)
    return {
        "monedas": len(spot.UNIVERSE),
        "precio_fuente": "kraken_ticker" if leido_precios is not None else "sin_precio_vivo",
        "senales_del_tick": len(nuevas),  # releidas del tick; la dedup real la hacen store, paper y alertas
        "paper_abiertos": abiertos,
        "paper_cerrados": cerrados,
        "alertas_creadas": len(alertas),
    }
