"""Persistencia de derivados cripto: guardado idempotente y retencion declarada.

Idempotente por las claves unicas de ``cripto_velas`` / ``cripto_funding`` /
``cripto_oi_snapshots``: regrabar la misma lectura no duplica filas. La
retencion es un valor DECLARADO (no medido), pineado en tests; el borrado lo
ejecuta quien llama (un job del escaner, PR 6), no un trigger oculto.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Delete, delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.models.cripto_derivados import CriptoFunding, CriptoOiSnapshot, CriptoVela
from app.models.cripto_signal import CriptoSignal
from app.services.connectors.cripto_derivados import (
    INTERVALO_VELA_MINUTOS,
    Candle,
    FundingRate,
    OpenInterest,
)
from app.services.cripto_scanner import SignalDraft

# Retencion DECLARADA: 1 vela/h x 120 dias cubre indicadores de medio plazo;
# funding ~3/dia x 120 dias; OI ~1 snapshot/h x 30 dias. Valores de diseno.
RETENCION_VELAS_DIAS = 120
RETENCION_FUNDING_DIAS = 120
RETENCION_OI_DIAS = 30

FUENTE_KRAKEN = "Kraken"


def _naive_utc(ts: datetime) -> datetime:
    """SQLite devuelve datetimes naive; compara siempre en UTC naive."""
    return ts.astimezone(UTC).replace(tzinfo=None) if ts.tzinfo else ts


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def save_velas(db: Session, tenant_id: int, velas: list[Candle]) -> int:
    """Inserta las velas que falten de la serie; devuelve cuantas se insertan."""
    if not velas:
        return 0
    simbolo = velas[0].simbolo
    existentes = set(
        db.execute(
            select(CriptoVela.ts_utc).where(
                CriptoVela.tenant_id == tenant_id,
                CriptoVela.simbolo == simbolo,
                CriptoVela.fuente == FUENTE_KRAKEN,
                CriptoVela.intervalo_min == INTERVALO_VELA_MINUTOS,
            )
        ).scalars()
    )
    insertadas = 0
    for v in velas:
        if _naive_utc(v.ts) in existentes:
            continue
        db.add(
            CriptoVela(
                tenant_id=tenant_id,
                simbolo=v.simbolo,
                fuente=FUENTE_KRAKEN,
                intervalo_min=INTERVALO_VELA_MINUTOS,
                ts_utc=_naive_utc(v.ts),
                apertura=_dec(v.apertura),
                maximo=_dec(v.maximo),
                minimo=_dec(v.minimo),
                cierre=_dec(v.cierre),
                volumen=_dec(v.volumen),
            )
        )
        insertadas += 1
    db.commit()
    return insertadas


def save_funding(db: Session, tenant_id: int, f: FundingRate) -> bool:
    """Inserta el funding si esa hora de cobro no estaba; True si es nuevo."""
    existe = db.execute(
        select(CriptoFunding.id).where(
            CriptoFunding.tenant_id == tenant_id,
            CriptoFunding.simbolo == f.simbolo,
            CriptoFunding.ts_funding_utc == _naive_utc(f.ts_funding),
        )
    ).first()
    if existe:
        return False
    db.add(
        CriptoFunding(
            tenant_id=tenant_id,
            simbolo=f.simbolo,
            tasa=_dec(f.tasa),
            proxima_tasa=None if f.proxima_tasa is None else _dec(f.proxima_tasa),
            ts_funding_utc=_naive_utc(f.ts_funding),
            ts_dato_utc=_naive_utc(f.ts_dato),
            leido_utc=_naive_utc(f.leido),
        )
    )
    db.commit()
    return True


def save_oi(db: Session, tenant_id: int, o: OpenInterest) -> bool:
    """Inserta el snapshot si ese ts de dato no estaba; True si es nuevo."""
    existe = db.execute(
        select(CriptoOiSnapshot.id).where(
            CriptoOiSnapshot.tenant_id == tenant_id,
            CriptoOiSnapshot.simbolo == o.simbolo,
            CriptoOiSnapshot.ts_dato_utc == _naive_utc(o.ts_dato),
        )
    ).first()
    if existe:
        return False
    db.add(
        CriptoOiSnapshot(
            tenant_id=tenant_id,
            simbolo=o.simbolo,
            contratos=_dec(o.contratos),
            usd=_dec(o.usd),
            ts_dato_utc=_naive_utc(o.ts_dato),
            leido_utc=_naive_utc(o.leido),
        )
    )
    db.commit()
    return True


def purge_retencion(db: Session, now: datetime) -> dict[str, int]:
    """Borra lo mas viejo que la retencion declarada. Borde: el corte es estricto
    (una fila de exactamente RETENCION_*_DIAS de edad SE QUEDA)."""
    t = _naive_utc(now)
    cortes = {
        "cripto_velas": t - timedelta(days=RETENCION_VELAS_DIAS),
        "cripto_funding": t - timedelta(days=RETENCION_FUNDING_DIAS),
        "cripto_oi_snapshots": t - timedelta(days=RETENCION_OI_DIAS),
    }
    def _borra(stmt: Delete) -> int:
        result = db.execute(stmt)
        assert isinstance(result, CursorResult)
        return result.rowcount

    borradas = {
        "cripto_velas": _borra(delete(CriptoVela).where(CriptoVela.ts_utc < cortes["cripto_velas"])),
        "cripto_funding": _borra(
            delete(CriptoFunding).where(CriptoFunding.ts_funding_utc < cortes["cripto_funding"])
        ),
        "cripto_oi_snapshots": _borra(
            delete(CriptoOiSnapshot).where(CriptoOiSnapshot.ts_dato_utc < cortes["cripto_oi_snapshots"])
        ),
    }
    db.commit()
    return borradas


def save_signals(db: Session, tenant_id: int, senales: list[SignalDraft]) -> int:
    """Graba senales del escaner; la clave unica hace la grabacion idempotente."""
    if not senales:
        return 0
    existentes = {
        (simbolo, tipo, ts)
        for simbolo, tipo, ts in db.execute(
            select(CriptoSignal.simbolo, CriptoSignal.tipo, CriptoSignal.ts_dato_utc).where(
                CriptoSignal.tenant_id == tenant_id
            )
        ).all()
    }
    insertadas = 0
    for s in senales:
        clave = (s.simbolo, s.tipo, _naive_utc(s.ts_dato))
        if clave in existentes:
            continue
        db.add(
            CriptoSignal(
                tenant_id=tenant_id,
                simbolo=s.simbolo,
                tipo=s.tipo,
                valor=_dec(s.valor),
                umbral=_dec(s.umbral),
                fuente=s.fuente,
                ts_dato_utc=_naive_utc(s.ts_dato),
                leido_utc=_naive_utc(s.leido),
            )
        )
        existentes.add(clave)
        insertadas += 1
    db.commit()
    return insertadas
