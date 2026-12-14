"""Pulso de hoy: amplitud de mercado y frescura del precio, en un vistazo.

Patrón tipo OpenStock/PanWatch portado como motor puro: recibe cotizaciones
ya traídas por las fuentes existentes (cada una con su fuente y su hora) y
devuelve el resumen del día —suben/bajan, mediana, % sobre la media de 50,
sectores y mayores movimientos— declarando siempre qué precios están
antiguos. No trae datos ni pinta nada: la superficie que lo consuma decide.

Tras flag apagado: ``PULSO_HOY_ENABLED`` (solo ``1``/``true`` lo enciende).
Con el flag apagado ningún llamante debe construir el pulso; el motor en sí
es cálculo puro sin efectos.
"""

from __future__ import annotations

import math
import os
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

FLAG = "PULSO_HOY_ENABLED"
_ZONA = ZoneInfo("Europe/Madrid")
# Un precio con hora futura más allá de este margen es un error de fuente,
# no frescura: se marca antiguo para que nadie lo pinte como actual.
_MARGEN_FUTURO = timedelta(seconds=60)


def enabled() -> bool:
    return os.environ.get(FLAG, "").strip().lower() in ("1", "true")


@dataclass(frozen=True)
class Cotizacion:
    ticker: str
    precio: float
    cierre_anterior: float
    fuente: str
    hora: datetime  # con zona; sin zona no se sabe qué hora es
    sector: str | None = None
    media_50: float | None = None

    def __post_init__(self) -> None:
        if not self.ticker.strip():
            raise ValueError("ticker vacío")
        if not self.fuente.strip():
            raise ValueError(f"{self.ticker}: precio sin fuente declarada")
        if self.hora.tzinfo is None:
            raise ValueError(f"{self.ticker}: hora del precio sin zona horaria")
        for nombre, valor in (("precio", self.precio), ("cierre_anterior", self.cierre_anterior)):
            if not math.isfinite(valor) or valor <= 0:
                raise ValueError(f"{self.ticker}: {nombre} no válido: {valor!r}")
        if self.media_50 is not None and (not math.isfinite(self.media_50) or self.media_50 <= 0):
            raise ValueError(f"{self.ticker}: media_50 no válida: {self.media_50!r}")

    @property
    def variacion_pct(self) -> float:
        return (self.precio / self.cierre_anterior - 1.0) * 100.0

    def es_antigua(self, ahora: datetime, max_edad: timedelta) -> bool:
        edad = ahora - self.hora
        return edad > max_edad or edad < -_MARGEN_FUTURO


def etiqueta_precio(cotizacion: Cotizacion, ahora: datetime) -> str:
    """«123,45 · Yahoo · 15:42 · hace 3 min»: precio, fuente y hora juntos."""
    precio = f"{cotizacion.precio:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    hora = cotizacion.hora.astimezone(_ZONA).strftime("%H:%M")
    edad_min = int((ahora - cotizacion.hora).total_seconds() // 60)
    if edad_min < 0:
        antiguedad = "hora futura"
    elif edad_min == 0:
        antiguedad = "ahora"
    elif edad_min < 60:
        antiguedad = f"hace {edad_min} min"
    elif edad_min < 60 * 24:
        antiguedad = f"hace {edad_min // 60} h"
    else:
        antiguedad = f"hace {edad_min // (60 * 24)} d"
    return f"{precio} · {cotizacion.fuente} · {hora} · {antiguedad}"


def pulso(
    cotizaciones: list[Cotizacion],
    ahora: datetime,
    *,
    max_edad_minutos: int = 15,
    mayores: int = 5,
) -> dict:
    """Resumen del día. Lista vacía devuelve ceros y ``None``, nunca inventa."""
    if ahora.tzinfo is None:
        raise ValueError("ahora sin zona horaria")
    if max_edad_minutos < 0:
        raise ValueError("max_edad_minutos negativo")
    max_edad = timedelta(minutes=max_edad_minutos)
    variaciones = [c.variacion_pct for c in cotizaciones]
    suben = sum(1 for v in variaciones if v > 0)
    bajan = sum(1 for v in variaciones if v < 0)
    antiguas = [c.ticker for c in cotizaciones if c.es_antigua(ahora, max_edad)]
    con_media = [c for c in cotizaciones if c.media_50 is not None]
    sectores: dict[str, list[float]] = {}
    for c in cotizaciones:
        if c.sector:
            sectores.setdefault(c.sector, []).append(c.variacion_pct)
    ordenadas = sorted(cotizaciones, key=lambda c: c.variacion_pct, reverse=True)
    total = len(cotizaciones)
    bajadas = list(reversed(ordenadas[-mayores:])) if mayores > 0 else []
    return {
        "total": total,
        "suben": suben,
        "bajan": bajan,
        "sin_cambio": total - suben - bajan,
        "amplitud": (suben / bajan) if bajan else None,
        "variacion_mediana_pct": statistics.median(variaciones) if variaciones else None,
        "sobre_media_50_pct": (
            100.0 * sum(1 for c in con_media if c.precio > c.media_50) / len(con_media)
            if con_media
            else None
        ),
        "sectores_mediana_pct": {
            sector: statistics.median(vals) for sector, vals in sorted(sectores.items())
        },
        "mayores_subidas": [
            {"ticker": c.ticker, "variacion_pct": c.variacion_pct}
            for c in ordenadas[:mayores]
            if c.variacion_pct > 0
        ],
        "mayores_bajadas": [
            {"ticker": c.ticker, "variacion_pct": c.variacion_pct}
            for c in bajadas
            if c.variacion_pct < 0
        ],
        "antiguas": antiguas,
        "cobertura_fresca_pct": (100.0 * (total - len(antiguas)) / total) if total else None,
        "fuentes": sorted({c.fuente for c in cotizaciones}),
        "hora_mas_reciente": max((c.hora for c in cotizaciones), default=None),
    }
