"""Lector de participaciones significativas CNMV (PS-ES) ya ingeridas.

La ingesta diaria (``cnmv_ps_ingestion``) guardaba filas ``form="PS-ES"``
que nadie leía: ownership filtra formas SEC y el tool Cerebro 13D/G ni
filtraba, así que una fila PS podía salir mal etiquetada como 13D/G >5 %.
Este lector las sirve como lo que son: registro oficial CNMV, porcentaje
declarado (A+B) y fecha de registro; acciones del titular N/D (la tabla
CNMV no las declara, nunca se derivan del porcentaje).

Superficie tras flag apagado ``CNMV_PS_SURFACE_ENABLED``: con el flag
apagado el lector declara ``disabled`` y ningún consumidor cambia.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tenancy import tenant_filters
from app.models import Schedule13DGFiling
from app.services.connectors.cnmv_ps import FORM

SOURCE = "CNMV · participaciones significativas (registro oficial)"
THRESHOLDS = (3.0, 5.0, 10.0)


def cnmv_ps_positions(db: Session, ticker: str) -> dict[str, Any]:
    """Última notificación por titular para el ticker, o estado honesto."""
    normalized = (ticker or "").strip().upper()
    if not get_settings().cnmv_ps_surface_enabled:
        return {"status": "disabled", "source": SOURCE, "ticker": normalized,
                "holders": []}
    rows = db.scalars(
        select(Schedule13DGFiling)
        .where(
            *tenant_filters(db, Schedule13DGFiling),
            Schedule13DGFiling.form == FORM,
            Schedule13DGFiling.issuer_ticker == normalized,
        )
        .order_by(
            Schedule13DGFiling.filing_date.desc().nulls_last(),
            Schedule13DGFiling.id.desc(),
        )
    ).all()
    latest: dict[str, Schedule13DGFiling] = {}
    for row in rows:
        key = (row.holder_name or "").strip().upper()
        if key and key not in latest:
            latest[key] = row
    holders = []
    for row in latest.values():
        detail = (row.holders or [{}])[0] if isinstance(row.holders, list) else {}
        pct = row.percent_of_class
        holders.append({
            "holder_name": row.holder_name,
            "pct_total": pct,
            "pct_direct": detail.get("pct_direct"),
            "pct_indirect": detail.get("pct_indirect"),
            "pct_instruments": detail.get("pct_instruments"),
            # La tabla CNMV no declara acciones: N/D, nunca derivado.
            "shares": None,
            "registry_date": row.filing_date,
            "thresholds_crossed": [t for t in THRESHOLDS if pct is not None and pct >= t],
            "source_url": row.source_url,
        })
    holders.sort(key=lambda h: (h["pct_total"] is None, -(h["pct_total"] or 0)))
    return {
        "status": "ok" if holders else "sin_datos",
        "source": SOURCE,
        "ticker": normalized,
        "holders": holders,
        "note": (
            "Porcentaje declarado a la CNMV (directo+indirecto+instrumentos); "
            "sin filas no es 0 %: es sin notificación ingerida para este emisor."
        ),
    }
