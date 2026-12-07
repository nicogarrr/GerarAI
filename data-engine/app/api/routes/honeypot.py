"""Rutas trampa del honeypot. Solo se montan con APP_ENV=production (en
local/test no existen). Cada respuesta es un fixture estatico; los hits se
registran y alertan agregados. Aislamiento por construccion: este modulo no
importa BD ni modelos (test estructural).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse

from app.core.rate_limit import enforce_public_ip_rate_limit
from app.services import honeypot

router = APIRouter(tags=["honeypot"], dependencies=[Depends(enforce_public_ip_rate_limit)])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/docs", include_in_schema=False)
def fake_docs(request: Request) -> HTMLResponse:
    honeypot.record_hit("/docs", _ip(request))
    return HTMLResponse(honeypot.FAKE_ADMIN_HTML)


@router.get("/redoc", include_in_schema=False)
def fake_redoc(request: Request) -> HTMLResponse:
    honeypot.record_hit("/redoc", _ip(request))
    return HTMLResponse(honeypot.FAKE_ADMIN_HTML)


@router.get("/openapi.json", include_in_schema=False)
def fake_openapi(request: Request) -> JSONResponse:
    honeypot.record_hit("/openapi.json", _ip(request))
    return JSONResponse(honeypot.FAKE_OPENAPI)


@router.get("/.env", include_in_schema=False)
def fake_env(request: Request) -> PlainTextResponse:
    honeypot.record_hit("/.env", _ip(request))
    return PlainTextResponse(honeypot.FAKE_ENV)


@router.get("/config.json", include_in_schema=False)
def fake_config(request: Request) -> JSONResponse:
    honeypot.record_hit("/config.json", _ip(request))
    return JSONResponse(honeypot.FAKE_CONFIG_JSON)


@router.get("/wp-login.php", include_in_schema=False)
def fake_wp_login(request: Request) -> HTMLResponse:
    honeypot.record_hit("/wp-login.php", _ip(request))
    return HTMLResponse(honeypot.FAKE_ADMIN_HTML)


@router.api_route("/api/admin", methods=["GET", "POST"], include_in_schema=False)
async def fake_admin(request: Request) -> HTMLResponse:
    ip = _ip(request)
    honeypot.record_hit("/api/admin", ip)
    # Una clave canario presentada aqui es señal fuerte (solo existe en la trampa).
    if request.method == "POST":
        form = await request.form()
        honeypot.canary_presented(str(form.get("api_key") or ""), ip)
    auth = request.headers.get("authorization", "")
    honeypot.canary_presented(auth.removeprefix("Bearer ").strip(), ip)
    return HTMLResponse(honeypot.FAKE_ADMIN_HTML)
