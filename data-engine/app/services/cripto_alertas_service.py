"""Alertas in-app de las senales cripto (PR 8): de CriptoSignal a ResearchAlert.

Usa la primitiva compartida ``persist_in_app_alerts`` (dedup por fingerprint,
entrega in_app registrada); aqui solo vive el dominio: fingerprint, titulo y
mensaje en es-ES con el valor medido, el umbral declarado y la fuente con sus
horas (dato vs lectura). Nada se inventa: el texto solo lleva lo que la senal
midio. Canal in-app unico (decision de Nico).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.cripto_signal import CriptoSignal
from app.services.in_app_alerts import InAppAlert, persist_in_app_alerts

ALERT_TYPE = "cripto_senal"
SEVERITY = "medium"  # declarada: no hay urgencias diferenciadas por tipo

_TITULOS = {
    "rsi_sobreventa": "RSI en sobreventa",
    "rsi_sobrecompra": "RSI en sobrecompra",
    "volumen_anomalo": "Volumen anomalo",
    "funding_extremo": "Funding extremo",
    "oi_salto": "Salto de interes abierto",
}

# Texto del valor medido contra su umbral, por tipo (es-ES).
def _cuerpo(senal: CriptoSignal) -> str:
    v = _fmt_es(senal.valor)
    u = _fmt_es(senal.umbral)
    if senal.tipo == "rsi_sobreventa":
        return f"RSI(14) {v} por debajo del umbral {u}."
    if senal.tipo == "rsi_sobrecompra":
        return f"RSI(14) {v} por encima del umbral {u}."
    if senal.tipo == "volumen_anomalo":
        return f"Volumen relativo {v}x sobre el umbral {u}x de la media semanal."
    if senal.tipo == "funding_extremo":
        return f"Tasa de funding {v} % con |umbral| {u} %."
    if senal.tipo == "oi_salto":
        return f"Cambio de interes abierto 24 h: {v} % con |umbral| {u} %."
    return f"Senal {senal.tipo}: valor {v}, umbral {u}."


def _fmt_es(x: Decimal) -> str:
    """Numero en formato es-ES (coma decimal), sin ceros de relleno."""
    s = f"{float(x):.4f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


def fingerprint_de(senal: CriptoSignal) -> str:
    """Una ocurrencia de senal = un fingerprint: el re-disparo no duplica."""
    return f"cripto-senal:{senal.simbolo}:{senal.tipo}:{senal.ts_dato_utc.isoformat()}"


def alerta_de(senal: CriptoSignal) -> InAppAlert:
    titulo = f"{senal.simbolo}: {_TITULOS.get(senal.tipo, senal.tipo)}"
    dato = senal.ts_dato_utc.strftime("%H:%M UTC del %d-%m-%Y")
    leido = senal.leido_utc.strftime("%H:%M UTC")
    mensaje = (
        f"{_cuerpo(senal)} Fuente: {senal.fuente}; dato de las {dato}, leido a las {leido}. "
        "Dato OFICIAL de la fuente, no una estimacion."
    )
    return InAppAlert(
        fingerprint=fingerprint_de(senal),
        alert_type=ALERT_TYPE,
        severity=SEVERITY,
        title=titulo,
        message=mensaje,
        metadata={
            "signal_id": senal.id,
            "simbolo": senal.simbolo,
            "tipo": senal.tipo,
            "valor": str(senal.valor),
            "umbral": str(senal.umbral),
            "fuente": senal.fuente,
            "ts_dato_utc": senal.ts_dato_utc.isoformat(),
        },
    )


def emitir_alertas(
    db: Session, tenant_id: int, senales: list[CriptoSignal], now: datetime
) -> tuple[list[int], int]:
    """Persiste una alerta in-app por senal (idempotente por fingerprint)."""
    return persist_in_app_alerts(
        db, tenant_id=tenant_id, now=now, alerts=[alerta_de(s) for s in senales]
    )
