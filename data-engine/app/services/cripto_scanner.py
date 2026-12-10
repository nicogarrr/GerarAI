"""Escaner cripto (PR 6): reglas puras que convierten lecturas en senales.

Cada regla dispara SOLO cuando el valor existe (None = sin dato = sin senal)
y supera el umbral en estricto: en el borde exacto NO hay senal. Los umbrales
son valores DECLARADOS de diseno (no medidos), pineados en tests; cambiarlos
es una decision de Nico.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cripto_derivados import CriptoOiSnapshot
from app.services import cripto_indicadores as indicadores
from app.services.connectors.cripto_derivados import (
    CriptoDerivadosClient,
)
from app.services.connectors.cripto_spot import Coin

# Umbrales DECLARADOS (diseno del escaner; ninguno medido en produccion):
RSI_SOBREVENTA = 30.0
RSI_SOBRECOMPRA = 70.0
VOLUMEN_ANOMALO = 2.0  # volumen 24 h >= 2x la media de 7 dias
FUNDING_EXTREMO_ABS = 0.001  # |tasa| >= 0,1 % por periodo de 8 h
OI_SALTO_PCT = 10.0  # |cambio de OI en 24 h| >= 10 %


@dataclass(frozen=True)
class SignalDraft:
    simbolo: str
    tipo: str
    valor: float  # valor medido que dispara
    umbral: float  # umbral declarado violado
    fuente: str
    ts_dato: datetime
    leido: datetime


def _hora_vela(t: datetime) -> datetime:
    """Bucket de 1 h (la vela) de un ts: la dedup de senales es por hora de vela.

    Los ts que publica OKX se mueven en cada refresco; sin este bucket una
    condicion persistente (RSI < 30 durante horas) creaba una senal nueva por
    tick, con su paper trade y su alerta. Con el bucket, el re-disparo dentro
    de la misma vela cae en la clave unica y no duplica."""
    return t.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def evaluar(
    simbolo: str,
    *,
    rsi: float | None,
    volumen_relativo: float | None,
    funding_tasa: float | None,
    oi_cambio_pct: float | None,
    ts_vela: datetime,
    ts_funding: datetime,
    ts_oi: datetime,
    leido: datetime,
) -> list[SignalDraft]:
    """Evalua las reglas sobre UNA lectura de una moneda. Sin dato = sin senal.

    Cada senal lleva el ts de SU fuente: RSI/volumen el de la ultima vela
    cerrada de Kraken, funding y OI el que publica OKX. Todos pasan por el
    bucket de 1 h: la clave de dedup es (simbolo, tipo, hora de vela)."""
    out: list[SignalDraft] = []

    def senal(tipo: str, valor: float, umbral: float, fuente: str, ts: datetime) -> None:
        out.append(
            SignalDraft(
                simbolo=simbolo, tipo=tipo, valor=valor, umbral=umbral,
                fuente=fuente, ts_dato=_hora_vela(ts), leido=leido,
            )
        )

    if rsi is not None:
        if rsi < RSI_SOBREVENTA:
            senal("rsi_sobreventa", rsi, RSI_SOBREVENTA, "Kraken", ts_vela)
        elif rsi > RSI_SOBRECOMPRA:
            senal("rsi_sobrecompra", rsi, RSI_SOBRECOMPRA, "Kraken", ts_vela)
    if volumen_relativo is not None and volumen_relativo > VOLUMEN_ANOMALO:
        senal("volumen_anomalo", volumen_relativo, VOLUMEN_ANOMALO, "Kraken", ts_vela)
    if funding_tasa is not None and abs(funding_tasa) > FUNDING_EXTREMO_ABS:
        senal("funding_extremo", funding_tasa, FUNDING_EXTREMO_ABS, "OKX", ts_funding)
    if oi_cambio_pct is not None and abs(oi_cambio_pct) > OI_SALTO_PCT:
        senal("oi_salto", oi_cambio_pct, OI_SALTO_PCT, "OKX", ts_oi)
    return out


# OI: se compara contra el snapshot mas reciente de hace al menos 23 h; sin
# referencia asi, oi_cambio_pct es None (sin dato = sin senal).
OI_REFERENCIA_MIN_HORAS = 23
OI_REFERENCIA_MAX_HORAS = 25


def oi_cambio_pct_24h(db: Session, tenant_id: int, simbolo: str, actual: float, now: datetime) -> float | None:
    """Cambio % de OI contra el snapshot de hace ~24 h; None si no hay referencia."""
    t = now.astimezone(UTC).replace(tzinfo=None)
    fila = db.execute(
        select(CriptoOiSnapshot.usd)
        .where(
            CriptoOiSnapshot.tenant_id == tenant_id,
            CriptoOiSnapshot.simbolo == simbolo,
            CriptoOiSnapshot.ts_dato_utc <= t - timedelta(hours=OI_REFERENCIA_MIN_HORAS),
            CriptoOiSnapshot.ts_dato_utc >= t - timedelta(hours=OI_REFERENCIA_MAX_HORAS),
        )
        .order_by(CriptoOiSnapshot.ts_dato_utc.desc())
        .limit(1)
    ).first()
    if fila is None or float(fila[0]) == 0:
        return None
    return (actual - float(fila[0])) / float(fila[0]) * 100


async def scan_coin(
    db: Session,
    tenant_id: int,
    coin: Coin,
    client: CriptoDerivadosClient,
    now: datetime,
) -> list[SignalDraft]:
    """Sondea una moneda, persiste lecturas y devuelve las senales grabadas.

    El import del store es local: el store importa SignalDraft de este modulo
    y un import en cabecera seria circular."""
    from app.services import cripto_derivados_store as store

    velas, leido_velas = await client.candles(coin)
    store.save_velas(db, tenant_id, velas)
    funding = await client.funding(coin)
    store.save_funding(db, tenant_id, funding)
    oi = await client.open_interest(coin)
    store.save_oi(db, tenant_id, oi)
    cierres = [v.cierre for v in velas]
    volumenes = [v.volumen for v in velas]
    # ts_vela: apertura de la ultima vela CERRADA (el conector descarta la
    # vela en formacion); las senales de Kraken llevan ESTE ts, no el de OKX.
    ts_vela = velas[-1].ts if velas else leido_velas
    drafts = evaluar(
        coin.simbolo,
        rsi=indicadores.rsi(cierres),
        volumen_relativo=indicadores.volumen_relativo(volumenes),
        funding_tasa=funding.tasa,
        oi_cambio_pct=oi_cambio_pct_24h(db, tenant_id, coin.simbolo, oi.usd, now),
        ts_vela=ts_vela,
        ts_funding=funding.ts_dato,
        ts_oi=oi.ts_dato,
        leido=leido_velas,
    )
    store.save_signals(db, tenant_id, drafts)
    store.purge_retencion(db, now)
    return drafts
