"""Endpoints de lectura para Asistenta (relay HMAC, sin sesion).

GET /api/asistenta/{tesis,cartera,alertas,resumen}: la contraparte del
cliente de lectura de Asistenta. APAGADOS por defecto
(ASISTENTA_LECTURA_ENABLED): sin firma responden 401 como toda ruta
privada (barrido de auth); con firma valida y flag apagado, 404. Con el flag, la autenticacion ES la firma v2 metodo+ruta con
secreto propio (lectura o resumen segun la ruta); ver
app/services/asistenta_lectura.py. Solo lectura: ningun metodo mutante.
"""
from fastapi import APIRouter, Header, HTTPException

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services import asistenta_lectura as service

router = APIRouter()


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


@router.get("/api/asistenta/tesis")
def tesis(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/tesis", x_asistenta_timestamp,
                  x_asistenta_signature, service.tesis_payload)


@router.get("/api/asistenta/cartera")
def cartera(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/cartera", x_asistenta_timestamp,
                  x_asistenta_signature, service.cartera_payload)


@router.get("/api/asistenta/alertas")
def alertas(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/alertas", x_asistenta_timestamp,
                  x_asistenta_signature, service.alertas_payload)


@router.get("/api/asistenta/resumen")
def resumen(
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    return _serve("/api/asistenta/resumen", x_asistenta_timestamp,
                  x_asistenta_signature, service.resumen_payload)
