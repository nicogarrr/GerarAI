"""Ciclo del escaner cripto (PR 11): fetch -> store -> scan -> paper -> alertas.

Un tick: para cada moneda del universo (8 con perpetuo, declarado) corre
``scan_coin`` (sondea, persiste lecturas, evalua y graba senales), y despues:
- abre paper trades de las senales NUEVAS del tick (precio de entrada = ultimo
  cierre persistido, dato real leido; nunca inventado),
- cierra por horizonte los que cumplieron 24 h (mismos precios leidos),
- emite las alertas in-app de las senales nuevas (dedup por fingerprint).

Todo es idempotente: repetir el tick con la misma lectura no duplica senales
(clave unica), ni paper trades (unique por signal_id), ni alertas (fingerprint).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cripto_derivados import CriptoVela
from app.models.cripto_signal import CriptoSignal
from app.services import cripto_alertas_service, cripto_paper_service
from app.services.connectors import cripto_spot as spot
from app.services.connectors.cripto_derivados import CriptoDerivadosClient
from app.services.cripto_scanner import scan_coin


def _ultimo_cierre(db: Session, tenant_id: int, simbolo: str) -> Any:
    """Ultimo cierre PERSISTIDO de la moneda (dato leido, no inventado)."""
    return db.execute(
        select(CriptoVela.cierre)
        .where(CriptoVela.tenant_id == tenant_id, CriptoVela.simbolo == simbolo)
        .order_by(CriptoVela.ts_utc.desc())
        .limit(1)
    ).scalar_one_or_none()


async def ciclo_escaner(
    db: Session, tenant_id: int, client: CriptoDerivadosClient, now: datetime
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
    precios = {
        coin.simbolo: cierre
        for coin in spot.UNIVERSE
        if (cierre := _ultimo_cierre(db, tenant_id, coin.simbolo)) is not None
    }
    abiertos = sum(
        1
        for s in nuevas
        if s.simbolo in precios
        and cripto_paper_service.abrir_desde_senal(db, tenant_id, s, precios[s.simbolo], now) is not None
    )
    cerrados = cripto_paper_service.cerrar_por_horizonte(db, tenant_id, precios, now)
    alertas, _ = cripto_alertas_service.emitir_alertas(db, tenant_id, nuevas, now)
    return {
        "monedas": len(spot.UNIVERSE),
        "senales_del_tick": len(nuevas),  # releidas del tick; la dedup real la hacen store, paper y alertas
        "paper_abiertos": abiertos,
        "paper_cerrados": cerrados,
        "alertas_creadas": len(alertas),
    }
