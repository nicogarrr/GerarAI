"""Sonda de validez de una clave BYOK guardada.

Solo usa la clave del espacio (nunca la global), hace una llamada mínima al
proveedor, no escribe caché ni datos y nunca incluye la clave ni la URL con
credenciales en el resultado. Clasifica: ok / invalid / quota / plan /
unreachable / not_configured.
"""

from __future__ import annotations

import httpx
from sqlalchemy.orm import Session

from app.services import tenant_provider_settings_service as settings_service
from app.services.provider_catalog import get_provider_spec


def _auth(spec, api_key: str, api_secret: str | None = None) -> tuple[dict, dict, httpx.BasicAuth | None]:
    headers: dict[str, str] = {}
    params: dict[str, str] = {}
    auth = None
    if spec.provider_id == "alpaca":
        headers["APCA-API-KEY-ID"] = api_key
        if api_secret:
            headers["APCA-API-SECRET-KEY"] = api_secret
    elif spec.provider_id == "companies_house":
        auth = httpx.BasicAuth(api_key, "")
    elif spec.provider_id == "twelvedata":
        headers["Authorization"] = f"apikey {api_key}"
    elif spec.provider_id in {"massive", "intrinio"}:
        # EODHD no va aqui: autentica con api_token en query (catalogo),
        # asi que cae a la rama generica de params.
        headers["Authorization"] = f"Bearer {api_key}"
    elif spec.provider_id == "tiingo":
        headers["Authorization"] = f"Token {api_key}"
    elif spec.provider_id == "finnhub":
        headers["X-Finnhub-Token"] = api_key
    elif spec.auth_location == "header":
        headers[spec.auth_param] = api_key
    else:
        params[spec.auth_param] = api_key
    return headers, params, auth


def probe_provider_key(db: Session, tenant_id: int, provider_id: str, *, client=None) -> dict:
    spec = get_provider_spec(provider_id)
    if spec is None:
        raise ValueError(f"proveedor_desconocido: {provider_id!r}")
    api_key = settings_service.stored_api_key(db, tenant_id, provider_id)
    if not api_key:
        return {"provider_id": provider_id, "status": "not_configured"}
    secret = (
        settings_service.stored_api_secret(db, tenant_id, provider_id)
        if spec.requires_secret else None
    )
    headers, params, auth = _auth(spec, api_key, secret)
    params.update(dict(spec.probe_params))
    url = f"{spec.base_url}{spec.probe_path}"
    try:
        if client is not None:
            response = client.get(url, headers=headers, params=params, auth=auth)
        elif provider_id == "openfigi":
            with httpx.Client(timeout=8) as http:
                response = http.post(
                    url,
                    headers=headers,
                    json=[{"idType": "TICKER", "idValue": "AAPL"}],
                )
        else:
            with httpx.Client(timeout=8, follow_redirects=False) as http:
                response = http.get(url, headers=headers, params=params, auth=auth)
    except httpx.HTTPError:
        return {"provider_id": provider_id, "status": "unreachable"}
    code = response.status_code
    if code in (401, 403):
        # 403 puede ser plan sin entitlement en algunos proveedores; sin
        # cuerpo fiable se clasifica invalid solo en 401.
        status = "invalid" if code == 401 else "plan"
    elif code == 402:
        status = "plan"
    elif code == 429:
        status = "quota"
    elif 200 <= code < 300:
        status = "ok"
        # Alpha Vantage/Finnhub pueden devolver 200 con error en el cuerpo.
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            text = " ".join(str(body.get(k, "")) for k in ("Error Message", "Note", "Information", "error"))
            if "api key" in text.lower() or "invalid" in text.lower():
                status = "invalid"
            elif "rate limit" in text.lower() or "frequency" in text.lower():
                status = "quota"
            elif provider_id == "finnhub" and body.get("c") in (0, 0.0, None):
                status = "plan"
    else:
        status = "unreachable"
    return {"provider_id": provider_id, "status": status}
