"""Panel cripto (PR 10): lectura serializada de senales e informe para la API.

Reglas de veracidad del doc de datos:
- Toda cifra lleva fuente, hora del dato y hora de la lectura.
- Dato con mas de 2 intervalos (2 h, velas de 1 h) = "desfasado" y SIN cifra:
  valor/umbral a null, nunca un numero viejo como si fuera actual.
- El informe devuelve None (SIN_DATOS) donde no hay cerrados; la UI muestra N/D.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.cripto_signal import CriptoSignal
from app.services.cripto_informes_service import informe_paper

LIMITE_SENALES = 50  # declarado
INTERVALO_MIN = 60  # velas de 1 h
MAX_INTERVALOS = 2  # mas de 2 intervalos = desfasado


def _cifra(x) -> str:
    """Decimal persistido -> texto sin ceros de relleno (29,00000000 -> 29)."""
    return format(x, "f").rstrip("0").rstrip(".").rstrip(",")


def _estado(ts_dato: datetime, now: datetime) -> str:
    t = ts_dato.replace(tzinfo=UTC) if ts_dato.tzinfo is None else ts_dato.astimezone(UTC)
    n = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    return "desfasado" if n - t > timedelta(minutes=INTERVALO_MIN * MAX_INTERVALOS) else "vigente"


def senales_panel(db: Session, tenant_id: int, now: datetime, limite: int = LIMITE_SENALES) -> dict[str, Any]:
    """Ultimas senales del tenant; una desfasada va sin cifras."""
    rows = db.execute(
        select(CriptoSignal)
        .where(CriptoSignal.tenant_id == tenant_id)
        .order_by(CriptoSignal.ts_dato_utc.desc(), CriptoSignal.id.desc())
        .limit(limite)
    ).scalars().all()
    senales = []
    for s in rows:
        estado = _estado(s.ts_dato_utc, now)
        senales.append({
            "simbolo": s.simbolo,
            "tipo": s.tipo,
            "estado": estado,
            # desfasado => sin cifra (regla del doc de datos)
            "valor": None if estado == "desfasado" else _cifra(s.valor),
            "umbral": None if estado == "desfasado" else _cifra(s.umbral),
            "fuente": s.fuente,
            "ts_dato_utc": s.ts_dato_utc.isoformat(),
            "leido_utc": s.leido_utc.isoformat(),
        })
    return {"senales": senales, "limite": limite, "devueltas": len(senales)}


def informe_panel(db: Session, tenant_id: int) -> dict[str, Any]:
    """Informe del paper trading como dict JSON-able; None = N/D honesto."""
    informe = informe_paper(db, tenant_id)
    out = asdict(informe)
    # Decimal -> str para JSON; None se conserva (N/D)
    def conv(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: conv(v) for k, v in x.items()}
        if isinstance(x, list):
            return [conv(v) for v in x]
        return None if x is None else (_cifra(x) if hasattr(x, "quantize") else x)

    return conv(out)
