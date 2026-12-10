"""Escaner cripto (PR 6): reglas puras que convierten lecturas en senales.

Cada regla dispara SOLO cuando el valor existe (None = sin dato = sin senal)
y supera el umbral en estricto: en el borde exacto NO hay senal. Los umbrales
son valores DECLARADOS de diseno (no medidos), pineados en tests; cambiarlos
es una decision de Nico.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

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


def evaluar(
    simbolo: str,
    *,
    rsi: float | None,
    volumen_relativo: float | None,
    funding_tasa: float | None,
    oi_cambio_pct: float | None,
    ts_dato: datetime,
    leido: datetime,
) -> list[SignalDraft]:
    """Evalua las reglas sobre UNA lectura de una moneda. Sin dato = sin senal."""
    out: list[SignalDraft] = []

    def senal(tipo: str, valor: float, umbral: float, fuente: str) -> None:
        out.append(
            SignalDraft(
                simbolo=simbolo, tipo=tipo, valor=valor, umbral=umbral,
                fuente=fuente, ts_dato=ts_dato, leido=leido,
            )
        )

    if rsi is not None:
        if rsi < RSI_SOBREVENTA:
            senal("rsi_sobreventa", rsi, RSI_SOBREVENTA, "Kraken")
        elif rsi > RSI_SOBRECOMPRA:
            senal("rsi_sobrecompra", rsi, RSI_SOBRECOMPRA, "Kraken")
    if volumen_relativo is not None and volumen_relativo > VOLUMEN_ANOMALO:
        senal("volumen_anomalo", volumen_relativo, VOLUMEN_ANOMALO, "Kraken")
    if funding_tasa is not None and abs(funding_tasa) > FUNDING_EXTREMO_ABS:
        senal("funding_extremo", funding_tasa, FUNDING_EXTREMO_ABS, "OKX")
    if oi_cambio_pct is not None and abs(oi_cambio_pct) > OI_SALTO_PCT:
        senal("oi_salto", oi_cambio_pct, OI_SALTO_PCT, "OKX")
    return out
