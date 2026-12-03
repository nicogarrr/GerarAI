"""GET /api/admin/memory-diagnostics: diagnostico de heap, solo lectura.

Apagado por defecto. Sin flag valida y token de >=32 chars la ruta responde
404 con el MISMO cuerpo que una ruta inexistente de FastAPI, y sin validar
parametros antes (``top`` se parsea despues del gate): no revela que existe.
Con el gate abierto exige X-Memory-Diagnostics-Token (tiempo constante), si no
403. Salida: ruta:linea, bytes y conteos. Sin valores ni tenant.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from app.core import memdiag
from app.core.config import get_settings

router = APIRouter(tags=["admin"])
TOKEN_HEADER = "x-memory-diagnostics-token"


@router.get("/admin/memory-diagnostics")
def memory_diagnostics(request: Request) -> dict[str, Any]:
    settings = get_settings()
    if not memdiag.gate_open(settings):
        raise HTTPException(status_code=404, detail="Not Found")
    if not memdiag.token_ok(settings.memory_diagnostics_token, request.headers.get(TOKEN_HEADER)):
        raise HTTPException(status_code=403, detail="Forbidden")
    return memdiag.report(memdiag.parse_top(request.query_params.get("top")))
