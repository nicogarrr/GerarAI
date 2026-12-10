"""Paper trading de senales cripto (PR 7): apertura desde senal y cierre por horizonte.

Reglas DECLARADAS (diseno minimo para medir las senales, NO una estrategia
calibrada; la calibracion sale de los informes del PR 9):
- Direccion: rsi_sobreventa -> long, rsi_sobrecompra -> short,
  funding_extremo con tasa negativa -> long, con tasa positiva -> short
  (lectura contrarian). volumen_anomalo y oi_salto no tienen direccion: no abren.
- Horizonte: cierre a las 24 h de la entrada (borde estricto: antes no cierra).
- Coste: fee fija declarada del 0,40 % por lado sobre el nocional (taker),
  version "kraken-taker-40bps-declarada-2026-12-10". Si cambia el supuesto,
  cambia la version; las filas viejas conservan la suya.
- Cantidad: 1 unidad base declarada (el PnL % no depende de ella).
- Sin solape: no se abre un trade si ya hay uno ABIERTO del mismo simbolo y
  direccion (L2 de la auditoria: una condicion persistente durante varias
  velas no apila trades correlacionados que sesgarian el hit rate).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cripto_paper import CriptoPaperTrade
from app.models.cripto_signal import CriptoSignal

HORIZONTE_HORAS = 24
FEE_TAKER_BPS = Decimal("40")  # 0,40 % por lado, DECLARADA
VERSION_COSTE = "kraken-taker-40bps-declarada-2026-12-10"
CANTIDAD = Decimal("1")

_DIRECCION = {
    "rsi_sobreventa": "long",
    "rsi_sobrecompra": "short",
}


def _naive(ts: datetime) -> datetime:
    return ts.astimezone(UTC).replace(tzinfo=None) if ts.tzinfo else ts


def _fee(precio: Decimal, cantidad: Decimal) -> Decimal:
    return (precio * cantidad * FEE_TAKER_BPS / Decimal(10000)).quantize(Decimal("0.00000001"))


def direccion_de(senal: CriptoSignal) -> str | None:
    """Direccion declarada de la senal; None = la senal no abre paper trade."""
    if senal.tipo in _DIRECCION:
        return _DIRECCION[senal.tipo]
    if senal.tipo == "funding_extremo":
        return "long" if senal.valor < 0 else "short"
    return None


def abrir_desde_senal(
    db: Session, tenant_id: int, senal: CriptoSignal, precio: Decimal, leido: datetime
) -> CriptoPaperTrade | None:
    """Abre el paper trade de una senal direccional. Idempotente por signal_id.

    ``precio`` es el ultimo precio leido de Kraken al evaluar (fuente ya
    declarada en la senal); nunca un precio inventado."""
    direccion = direccion_de(senal)
    if direccion is None or precio <= 0:
        return None
    existe = db.execute(
        select(CriptoPaperTrade.id).where(
            CriptoPaperTrade.tenant_id == tenant_id, CriptoPaperTrade.signal_id == senal.id
        )
    ).first()
    if existe:
        return None
    solapado = db.execute(
        select(CriptoPaperTrade.id).where(
            CriptoPaperTrade.tenant_id == tenant_id,
            CriptoPaperTrade.simbolo == senal.simbolo,
            CriptoPaperTrade.direccion == direccion,
            CriptoPaperTrade.status == "open",
        )
    ).first()
    if solapado:
        return None
    trade = CriptoPaperTrade(
        tenant_id=tenant_id,
        signal_id=senal.id,
        simbolo=senal.simbolo,
        direccion=direccion,
        entrada_precio=precio,
        entrada_ts_utc=_naive(senal.ts_dato_utc),
        entrada_leido_utc=_naive(leido),
        fee_entrada=_fee(precio, CANTIDAD),
        status="open",
        cantidad=CANTIDAD,
        version_coste=VERSION_COSTE,
    )
    db.add(trade)
    db.commit()
    return trade


def cerrar_por_horizonte(
    db: Session, tenant_id: int, precios: dict[str, Decimal], now: datetime
) -> int:
    """Cierra los abiertos con 24 h cumplidas al precio leido AHORA.

    ``precios`` = {simbolo: ultimo precio leido}; un simbolo sin precio se
    queda ABIERTO (sin dato no se cierra, nunca a precio inventado). Borde
    estricto: con menos de HORIZONTE_HORAS cumplidas no cierra."""
    t = _naive(now)
    abiertos = db.execute(
        select(CriptoPaperTrade).where(
            CriptoPaperTrade.tenant_id == tenant_id, CriptoPaperTrade.status == "open"
        )
    ).scalars().all()
    cerrados = 0
    for tr in abiertos:
        if tr.entrada_leido_utc > t - timedelta(hours=HORIZONTE_HORAS):
            continue
        precio = precios.get(tr.simbolo)
        if precio is None or precio <= 0:
            continue
        fee_salida = _fee(precio, tr.cantidad)
        tr.salida_precio = precio
        tr.salida_ts_utc = t
        tr.salida_motivo = "horizonte_24h"
        tr.fee_salida = fee_salida
        bruto = (precio - tr.entrada_precio) if tr.direccion == "long" else (tr.entrada_precio - precio)
        neto = bruto * tr.cantidad - tr.fee_entrada - fee_salida
        tr.pnl_pct_neto = (neto / (tr.entrada_precio * tr.cantidad) * 100).quantize(Decimal("0.000001"))
        tr.status = "closed"
        cerrados += 1
    db.commit()
    return cerrados
