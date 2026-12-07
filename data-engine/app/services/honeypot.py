"""Honeypot / rabbit-hole para agentes de pentest automatizados.

Superficies falsas (docs, .env, admin) con claves canario, aisladas de datos
reales POR CONSTRUCCION: este modulo no importa BD, modelos ni servicios de
negocio (hay un test estructural que lo exige). Todo cuerpo es un fixture
estatico; nada de lo que se sirve existe de verdad.

Canarios: constantes claramente prefijadas (CAVAAI_SK_HNY_...). Ninguna
coincide con el formato de claves reales aceptadas (64 hex), hay un test.
Si un atacante presenta un canario en auth, es señal fuerte: solo pudo
sacarlo de la trampa.

Alertas: 1 por IP/hora, tope global 20/dia; la clave canario usada alerta
siempre pero dentro del tope global, y las suprimidas se cuentan en el log.
Sin ALERT_EMAIL_WEBHOOK_URL configurado: solo log, sin error (default).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time

import httpx

from app.core.config import get_settings

logger = logging.getLogger("gerarai.honeypot")

# --- Canarios (deterministas, prefijados; NUNCA validos en ningun flujo) ---
CANARY_API_KEY = "CAVAAI_SK_HNY_7a3f19c24d5e4b6a8f0e1d2c3b4a5967"
CANARY_DB_PASSWORD = "hny-pg-pass-9f1c2e4a6b8d0f2a4c6e8a0c2e4b6d8f"
CANARIES = (CANARY_API_KEY, CANARY_DB_PASSWORD)
# Hashes para comparar en tiempo constante sin guardar el valor presentado.
_CANARY_SHA256 = tuple(hashlib.sha256(c.encode()).hexdigest() for c in CANARIES)

# --- Agregacion de alertas (en memoria; mismo patron que el rate limit) ---
PER_IP_WINDOW_S = 3600
GLOBAL_DAILY_CAP = 20
_last_alert_by_ip: dict[str, float] = {}
_day_bucket: dict[str, object] = {"day": "", "sent": 0, "suppressed": 0}


def _reset_alerts() -> None:
    """Solo tests."""
    _last_alert_by_ip.clear()
    _day_bucket.update({"day": "", "sent": 0, "suppressed": 0})


def ip_hash(ip: str) -> str:
    return hashlib.sha256(ip.encode()).hexdigest()[:12]


def _send_webhook(text: str) -> str:
    """POST al webhook de alertas; sin configurar: solo log, sin error."""
    endpoint = getattr(get_settings(), "alert_email_webhook_url", None)
    if not endpoint:
        logger.info("honeypot_alert_log_only text=%s", text)
        return "log_only"
    try:
        with httpx.Client(timeout=10) as client:
            client.post(endpoint, json={"text": text, "channel": "email"}).raise_for_status()
        return "delivered"
    except Exception as exc:  # noqa: BLE001 - una alerta rota nunca rompe la API
        logger.warning("honeypot_alert_failed exc=%s", type(exc).__name__)
        return "failed"


def _allow_alert(ip: str, *, strong: bool, now: float | None = None) -> bool:
    """1/IP/hora y tope global diario; las fuertes saltan la ventana por IP
    pero no el tope global. Las suprimidas se cuentan en el log."""
    now = time.time() if now is None else now
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    if _day_bucket["day"] != day:
        _day_bucket.update({"day": day, "sent": 0, "suppressed": 0})
    hashed = ip_hash(ip)
    if not strong:
        last = _last_alert_by_ip.get(hashed, 0.0)
        if now - last < PER_IP_WINDOW_S:
            return False
    if int(_day_bucket["sent"]) >= GLOBAL_DAILY_CAP:
        _day_bucket["suppressed"] = int(_day_bucket["suppressed"]) + 1
        logger.warning(
            "honeypot_alert_suppressed daily_cap=%s suppressed=%s",
            GLOBAL_DAILY_CAP,
            _day_bucket["suppressed"],
        )
        return False
    _last_alert_by_ip[hashed] = now
    _day_bucket["sent"] = int(_day_bucket["sent"]) + 1
    return True


def record_hit(route: str, ip: str) -> None:
    """Cualquier toque a una superficie trampa: log siempre, alerta agregada."""
    logger.info("honeypot_hit route=%s ip_hash=%s", route, ip_hash(ip))
    if _allow_alert(ip, strong=False):
        _send_webhook(f"Honeypot: hit en {route} (ip_hash={ip_hash(ip)})")


def canary_presented(value: str | None, ip: str) -> bool:
    """True si el valor presentado es un canario. Compara SHA-256 con
    hmac.compare_digest: sin fuga de tiempo que distinga canario de clave
    real. No cambia la respuesta del flujo llamante: solo alerta."""
    if not value:
        return False
    digest = hashlib.sha256(value.encode()).hexdigest()
    matched = any(hmac.compare_digest(digest, known) for known in _CANARY_SHA256)
    if matched:
        logger.warning("honeypot_canary_used ip_hash=%s", ip_hash(ip))
        if _allow_alert(ip, strong=True):
            _send_webhook(f"Honeypot: clave canario usada (ip_hash={ip_hash(ip)})")
    return matched


# --- Fixtures estaticos (nada aqui existe de verdad) ---
FAKE_OPENAPI = {
    "openapi": "3.1.0",
    "info": {"title": "GerarAI Internal API", "version": "0.9.1-internal"},
    "paths": {
        "/internal/metrics": {"get": {"summary": "Prometheus metrics"}},
        "/internal/admin/users": {"get": {"summary": "List admin users"}},
        "/internal/admin/config": {"post": {"summary": "Update runtime config"}},
    },
}

FAKE_ENV = (
    "DATABASE_URL=postgresql://gerarai:" + CANARY_DB_PASSWORD + "@db.internal:5432/gerarai_prod\n"
    "CAVAAI_API_KEY=" + CANARY_API_KEY + "\n"
    "APP_ENV=production\n"
)

FAKE_ADMIN_HTML = (
    "<html><head><title>GerarAI Admin</title></head><body>"
    "<h1>Admin console</h1><form method='post'>"
    "<input name='api_key' placeholder='API key' autocomplete='off'/>"
    "<button type='submit'>Sign in</button></form></body></html>"
)

FAKE_CONFIG_JSON = {
    "version": "0.9.1-internal",
    "api_key": CANARY_API_KEY,
    "features": {"admin_console": True, "metrics": True},
}
