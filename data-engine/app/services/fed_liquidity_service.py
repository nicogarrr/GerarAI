"""Liquidez neta de la Fed (H.4.1, Board of Governors) con fuente, fecha y formula.

Liquidez neta = activos totales de la Fed - Cuenta General del Tesoro (TGA)
- reverse repos con contrapartes (``Others`` del H.4.1), los tres a nivel del
miercoles de la MISMA publicacion. Es un indicador derivado de GerarAI, no una cifra oficial de la Fed.
El saldo semanal H.4.1 de Others no sustituye la serie diaria de
adjudicación ON RRP del NY Fed. Los reverse repos de oficiales extranjeros (FIMA) no se
restan. Si falta cualquier componente no se muestra ninguna cifra neta.

Licencia [leida 2026-12-10, federalreserve.gov/disclaimer.htm]: informacion
de dominio publico; citar al Board como fuente.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.fed_h41 import URL as H41_URL
from app.services.connectors.fed_h41 import FedH41Client, H41Error, H41Snapshot

FUENTE = "Board of Governors of the Federal Reserve System, estadística H.4.1"
FUENTE_URL = "https://www.federalreserve.gov/releases/h41/"
LICENCIA = (
    "Información de dominio público del Board of Governors; se cita al Board "
    "como fuente (federalreserve.gov/disclaimer.htm)."
)
REGISTRY_ID = "fed_h41"
UNIDAD = "millones de USD"
FORMULA = "Activos totales − Cuenta General del Tesoro − reverse repos de la categoría Others del H.4.1 (nivel del miércoles)"
NOTA_RRP = (
    "Saldo semanal de la categoría Others del H.4.1. No es la adjudicación diaria del programa ON RRP del NY Fed."
)
NOTA_FORMULA = (
    "Cálculo de GerarAI con saldos del H.4.1; no es una cifra oficial de la Reserva Federal. "
    "No resta los reverse repos de oficiales extranjeros. " + NOTA_RRP
)
# Umbral DECLARADO (no medido): el H.4.1 sale cada jueves; 14 dias cubren un
# jueves saltado por festivo mas margen.
MAX_AGE_DAYS = 14
# Cache DECLARADA (no medida): publicacion semanal; 1 hora es muy inferior.
CACHE_TTL_SECONDS = 3600
_cache: dict[str, tuple[float, H41Snapshot]] = {}


def clear_cache() -> None:
    _cache.clear()


def net_liquidity(snap: H41Snapshot) -> int:
    return snap.total_assets - snap.tga - snap.rrp_others


def _indicator(id_: str, nombre: str, valor: int | None, snap: H41Snapshot | None, estado: str, aviso: str | None, extra: dict | None = None) -> dict[str, Any]:
    iso = snap.wednesday.isoformat() if snap else None
    return {
        "id": id_,
        "nombre": nombre,
        "unidad": UNIDAD,
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "territorio": "Estados Unidos" if snap else None,
        "actualizado": snap.release_date.isoformat() if snap else None,
        "valor": valor,
        "periodo": iso,
        "periodo_texto": f"Miércoles {iso}" if iso else None,
        "estado": estado,
        "aviso": aviso,
        **(extra or {}),
    }


def build_indicators(snap: H41Snapshot, today: date) -> list[dict[str, Any]]:
    stale = (today - snap.release_date).days > MAX_AGE_DAYS
    estado = "desfasado" if stale else "ok"
    aviso = f"Dato desfasado: la última publicación es del {snap.release_date.isoformat()}." if stale else None
    return [
        _indicator("fed_activos_totales", "Activos totales de la Fed", snap.total_assets, snap, estado, aviso),
        _indicator("fed_tga", "Cuenta General del Tesoro (TGA)", snap.tga, snap, estado, aviso),
        _indicator(
            "fed_reverse_repo",
            "Reverse repos de la categoría Others (H.4.1)",
            snap.rrp_others,
            snap,
            estado,
            " ".join(part for part in (aviso, NOTA_RRP) if part),
        ),
        _indicator(
            "fed_liquidez_neta",
            "Liquidez neta de la Fed (cálculo de GerarAI)",
            net_liquidity(snap),
            snap,
            estado,
            " ".join(part for part in (aviso, NOTA_FORMULA) if part),
            {"formula": FORMULA, "nota": NOTA_FORMULA},
        ),
    ]


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "atribucion": FUENTE,
        "indicators": [
            _indicator(i, n, None, None, "no_disponible", reason)
            for i, n in (
                ("fed_activos_totales", "Activos totales de la Fed"),
                ("fed_tga", "Cuenta General del Tesoro (TGA)"),
                ("fed_reverse_repo", "Reverse repos de la categoría Others (H.4.1)"),
                ("fed_liquidez_neta", "Liquidez neta de la Fed"),
            )
        ],
    }


async def get_fed_liquidity(
    client: FedH41Client | None = None,
    today: date | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    today = today or local_today()
    client = client or FedH41Client()
    hit = _cache.get("snap")
    if hit is not None and 0 <= monotonic() - hit[0] < CACHE_TTL_SECONDS:
        snap = hit[1]
    else:
        try:
            snap = await client.latest()
        except (H41Error, UpstreamRateLimited):
            return _unavailable("La Reserva Federal no responde o cambió el formato. No se muestra ninguna cifra.")
        _cache["snap"] = (monotonic(), snap)
    if snap.release_date > today:
        return _unavailable("La fecha de publicación del H.4.1 está en el futuro. No se muestra ninguna cifra.")
    indicators = build_indicators(snap, today)
    status = "desfasado" if indicators[0]["estado"] == "desfasado" else "ok"
    return {"status": status, "atribucion": FUENTE, "url_publicacion": H41_URL, "indicators": indicators}


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes macro (macro_source_registry)."""
    fechas = [i["periodo"] for i in result["indicators"] if i.get("periodo")]
    publicaciones = [i["actualizado"] for i in result["indicators"] if i.get("actualizado")]
    return {
        "id": REGISTRY_ID,
        "nombre": "Liquidez neta de la Fed (H.4.1)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": max(fechas) if fechas else None,
        "actualizado": max(publicaciones) if publicaciones else None,
        "estado": result["status"],
    }
