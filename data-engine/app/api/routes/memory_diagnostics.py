"""GET /api/admin/memory-diagnostics: diagnostico de heap, solo lectura.

Apagado por defecto: sin MEMORY_DIAGNOSTICS_ENABLED=true y MEMORY_DIAGNOSTICS_TOKEN
la ruta responde 404 (no revela que existe). Con la flag, exige la cabecera
X-Memory-Diagnostics-Token (comparacion en tiempo constante); sin ella 403.
Salida: ruta:linea, bytes y conteos. Sin valores ni tenant.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.core import memdiag
from app.core.config import get_settings

router = APIRouter(tags=["admin"])
TOKEN_HEADER = "x-memory-diagnostics-token"


@router.get("/admin/memory-diagnostics")
def memory_diagnostics(
    request: Request, top: int = Query(20, ge=1, le=memdiag.MAX_TOP)
) -> dict[str, Any]:
    settings = get_settings()
    expected = getattr(settings, "memory_diagnostics_token", None)
    if not getattr(settings, "memory_diagnostics_enabled", False) or not expected:
        raise HTTPException(status_code=404, detail="Not found")
    if not memdiag.token_ok(expected, request.headers.get(TOKEN_HEADER)):
        raise HTTPException(status_code=403, detail="Forbidden")
    return memdiag.report(top)
