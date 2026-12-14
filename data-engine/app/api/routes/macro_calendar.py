"""Calendario macro oficial y resúmenes de 8-K de compañías seguidas."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.local_date import local_today
from app.core.ui_errors import ui_error
from app.services import (
    bea_macro_service,
    bis_macro_service,
    bls_cpi_effects_service,
    bls_macro_service,
    census_macro_service,
    cot_macro_service,
    dbnomics_macro_service,
    ecb_macro_service,
    eurostat_macro_service,
    fed_liquidity_service,
    macro_calendar_service,
    oecd_macro_service,
    sofr_iorb_service,
    sofr_macro_service,
    treasury_auctions_service,
    treasury_macro_service,
    worldbank_macro_service,
)
from app.services.eight_k_digest import eight_k_digest

router = APIRouter()


@router.get("/events")
async def macro_events(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=50),
) -> dict:
    """Eventos macro oficiales (FOMC, IPC, empleo...). Por defecto, 60 días.

    Una fuente caída marca ``status="partial"``/``"unavailable"``; nunca 5xx
    por fallo del proveedor y nunca fechas inventadas.
    """
    start = desde or local_today()  # día de Madrid, como /calendar
    try:
        end = hasta or (start + timedelta(days=60))
    except OverflowError as exc:
        # 9999-12-31 + 60 días no existe: error del cliente, no un 500.
        raise HTTPException(status_code=400, detail="Fecha fuera de rango") from exc
    try:
        result = await macro_calendar_service.get_macro_events(start, end)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=400, detail=str(exc) or "Fecha fuera de rango") from exc
    offset = (page - 1) * page_size
    return {
        **result,
        "page": page,
        "page_size": page_size,
        "events": result["events"][offset : offset + page_size],
    }


@router.get("/eurostat")
async def eurostat_indicators(
    subset: Literal["unemployment"] | None = None,
) -> dict:
    """Paro y PIB del area euro (Eurostat) con fuente y fecha del dato; N/D con aviso."""
    if subset == "unemployment":
        return await eurostat_macro_service.get_eurostat_indicators(unemployment_only=True)
    return await eurostat_macro_service.get_eurostat_indicators()


@router.get("/bea")
async def bea_indicators() -> dict:
    """PIB de EE. UU. (BEA, NIPA) con fuente, periodo y fecha de revision; N/D con aviso."""
    return await bea_macro_service.get_bea_indicators()


@router.get("/census")
async def census_indicators() -> dict:
    """Población, ingresos y vivienda de EE. UU. (Census, ACS 1-year) con fuente y año; N/D con aviso."""
    return await census_macro_service.get_census_indicators()


@router.get("/sofr")
async def sofr_indicators() -> dict:
    """SOFR y medias SOFR (30/90/180 días) del NY Fed con fuente, fecha y atribución; N/D con aviso."""
    return await sofr_macro_service.get_sofr_indicators()


@router.get("/fed-liquidity")
async def fed_liquidity() -> dict:
    """Liquidez neta de la Fed (activos - TGA - reverse repos, H.4.1) con fuente, miércoles y fórmula; N/D con aviso."""
    return await fed_liquidity_service.get_fed_liquidity()


@router.get("/sofr-iorb")
async def sofr_iorb() -> dict:
    """Diferencial SOFR menos IORB, en puntos básicos y solo para la misma fecha observada."""
    return await sofr_iorb_service.get_sofr_iorb()


@router.get("/oecd")
async def oecd_indicators() -> dict:
    """Tasa de paro armonizada de la OCDE con fuente, mes y cita exigida; N/D con aviso."""
    return await oecd_macro_service.get_oecd_indicators()


@router.get("/bls")
async def bls_indicators() -> dict:
    """Paro, empleo no agrícola e índice CPI de EE. UU. (BLS) con fuente, mes y fecha de consulta; N/D con aviso."""
    return await bls_macro_service.get_bls_indicators()


@router.get("/cpi-effects")
async def cpi_effects() -> dict:
    """Efectos oficiales del CPI-U sobre el total: mensual ajustado y anual sin ajustar."""
    return await bls_cpi_effects_service.get_cpi_effects()


@router.get("/worldbank")
async def worldbank_indicators() -> dict:
    """Indicadores macro por país del Banco Mundial (WDI) con fuente, año y atribución CC BY 4.0; N/D con aviso."""
    return await worldbank_macro_service.get_worldbank_indicators()


@router.get("/treasury")
async def treasury_indicators() -> dict:
    """Curva de tipos del Tesoro de EE. UU. (3M, 2Y, 10Y, 30Y) con fuente y fecha; N/D con aviso."""
    return await treasury_macro_service.get_treasury_indicators()


@router.get("/treasury-auctions")
async def treasury_auctions() -> dict:
    """Resultados finalizados de subastas del Tesoro de EE. UU. en la última semana."""
    return await treasury_auctions_service.get_treasury_auctions()


@router.get("/cot")
async def cot_indicators() -> dict:
    """Posicionamiento no comercial en futuros (CFTC COT) con fuente y fecha; N/D con aviso."""
    return await cot_macro_service.get_cot_indicators()


@router.get("/ecb")
async def ecb_indicators(subset: Literal["mro"] | None = None) -> dict:
    """Tipo del BCE, Euribor 3M y bono AAA a 10 anos con fuente y periodo; N/D con aviso."""
    if subset == "mro":
        return await ecb_macro_service.get_ecb_indicators(mro_only=True)
    return await ecb_macro_service.get_ecb_indicators()


@router.get("/bis")
async def bis_indicators() -> dict:
    """Tipos oficiales EE. UU./Reino Unido/zona euro (BIS WS_CBPOL) con fuente y fecha; N/D con aviso."""
    return await bis_macro_service.get_bis_indicators()


@router.get("/dbnomics")
async def dbnomics_indicators() -> dict:
    """Deuda publica bruta de Espana y Alemania, ultimo ano cerrado (FMI WEO via DBnomics); N/D con aviso."""
    return await dbnomics_macro_service.get_dbnomics_indicators()


@router.get("/8k")
def eight_k(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict:
    if db.info.get("tenant_id") is None:
        raise HTTPException(status_code=401, detail=ui_error(401, "research_identity_required").detail)
    return eight_k_digest(db, page=page, page_size=page_size)
