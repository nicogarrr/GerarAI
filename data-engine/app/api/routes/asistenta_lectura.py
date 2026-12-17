"""Endpoints de lectura para Asistenta (relay HMAC, sin sesion).

GET /api/asistenta/{tesis,cartera,alertas,resumen}: la contraparte del
cliente de lectura de Asistenta. APAGADOS por defecto
(ASISTENTA_LECTURA_ENABLED): sin firma responden 401 como toda ruta
privada (barrido de auth); con firma valida y flag apagado, 404. Con el flag, la autenticacion ES la firma v2 metodo+ruta con
secreto propio (lectura o resumen segun la ruta); ver
app/services/asistenta_lectura.py. Solo lectura: ningun metodo mutante.
"""
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services import asistenta_lectura as service

router = APIRouter()


# Contrato de lectura de Asistenta: la forma que ya devuelven los payloads
# de app/services/asistenta_lectura.py. extra="allow" + exclude_unset: el
# modelo declara el contrato sin filtrar ni inventar campos al servir
# (p. ej. valor_total_eur solo viaja si TODAS las posiciones tienen valor).
class _AsistentaItem(BaseModel):
    model_config = ConfigDict(extra="allow")


class AsistentaTesisItemOut(_AsistentaItem):
    id: str
    titulo: str
    ticker: str
    estado: str | None = None
    actualizada_en: str | None = None
    resumen: str | None = None


class AsistentaTesisOut(_AsistentaItem):
    version: int
    tesis: list[AsistentaTesisItemOut]


class AsistentaPosicionOut(_AsistentaItem):
    ticker: str
    nombre: str | None = None
    cantidad: float
    valor_eur: float | None = None
    peso_pct: float | None = None
    tesis_id: str | None = None


class AsistentaCarteraOut(_AsistentaItem):
    version: int
    posiciones: list[AsistentaPosicionOut] = Field(description="Primeras 200 posiciones con cantidad distinta de cero como máximo, en orden estable.")
    posiciones_truncadas: bool | None = None
    posiciones_totales: int | None = None
    valor_total_eur: float | None = None
    actualizado_en: str | None = None


class AsistentaAlertaItemOut(_AsistentaItem):
    id: str
    titulo: str
    severidad: str
    fecha: str | None = None
    texto: str | None = None


class AsistentaAlertasOut(_AsistentaItem):
    version: int
    alertas: list[AsistentaAlertaItemOut]


class AsistentaResumenItemOut(_AsistentaItem):
    title: str
    kind: str
    note: str
    ticker: str | None = None


class AsistentaResumenOut(_AsistentaItem):
    version: int
    items: list[AsistentaResumenItemOut]


def _serve(path: str, timestamp: str, signature: str, payload) -> dict:
    if not timestamp or not signature:
        raise HTTPException(401, "Firma de lectura no valida")
    settings = get_settings()
    if not getattr(settings, "asistenta_lectura_enabled", False):
        raise HTTPException(404, "No encontrado")
    secret = (
        getattr(settings, "asistenta_resumen_secret", None)
        if path.endswith("/resumen")
        else getattr(settings, "asistenta_lectura_secret", None)
    )
    service.verify_read_proof(secret, "GET", path, timestamp, signature)
    with SessionLocal() as db:
        return payload(db, service.owner_tenant(db))


@router.get("/api/asistenta/tesis", response_model=AsistentaTesisOut, response_model_exclude_unset=True)
def tesis(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/tesis", x_asistenta_timestamp,
                  x_asistenta_signature, service.tesis_payload)


@router.get("/api/asistenta/cartera", response_model=AsistentaCarteraOut, response_model_exclude_unset=True)
def cartera(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/cartera", x_asistenta_timestamp,
                  x_asistenta_signature, service.cartera_payload)


@router.get("/api/asistenta/alertas", response_model=AsistentaAlertasOut, response_model_exclude_unset=True)
def alertas(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/alertas", x_asistenta_timestamp,
                  x_asistenta_signature, service.alertas_payload)


@router.get("/api/asistenta/resumen", response_model=AsistentaResumenOut, response_model_exclude_unset=True)
def resumen(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/resumen", x_asistenta_timestamp,
                  x_asistenta_signature, service.resumen_payload)
