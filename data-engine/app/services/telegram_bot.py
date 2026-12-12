"""Comandos del bot de Telegram (webhook propio o relay de Asistenta).

Solo chats privados: en un grupo el bot no vincula, no desvincula y no
revela nada de la cuenta. El codigo /link es el reto de un solo uso de
telegram_link (10 min, hash en BD, confirmacion del propietario en la
app): quien lo tenga solo propone un chat, nunca activa avisos ni ve
datos. Sin token configurado no se responde nada (fail-closed).
"""

from __future__ import annotations

import hmac
import re
from collections.abc import Callable

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.services import telegram_link

HELP = (
    "Bot de avisos de GerarAI (investigación, no asesoramiento financiero).\n"
    "Comandos:\n"
    "/link <código> — vincular este chat (código de Ajustes → Conexiones, caduca en 10 min)\n"
    "/unlink — desvincular este chat y apagar los avisos\n"
    "/prefs — dónde cambiar tipos de aviso, silencio nocturno y resumen diario\n"
    "/help — esta ayuda"
)
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{16,128}$")


def verify_webhook_secret(configured: str | None, provided: str) -> None:
    """secret_token de setWebhook; sin secreto no hay webhook (503)."""
    if not configured or len(configured) < 32:
        raise HTTPException(503, "Webhook de Telegram sin configurar")
    if not hmac.compare_digest(
        (provided or "").encode("utf-8", "replace"), configured.encode()
    ):
        raise HTTPException(401, "Secreto de webhook no válido")


def send_bot_message(settings, chat_id: str, text: str) -> bool:
    """Respuesta del bot; sin canal activo/token no sale nada."""
    token = getattr(settings, "telegram_bot_token", None)
    if not getattr(settings, "telegram_enabled", False) or not token:
        return False
    endpoint = f"{settings.telegram_api_base_url.rstrip('/')}/bot{token}/sendMessage"
    try:
        with httpx.Client(timeout=float(settings.telegram_timeout_seconds)) as client:
            response = client.post(endpoint, json={"chat_id": chat_id, "text": text[:4090]})
            response.raise_for_status()
            return response.json().get("ok") is True
    except Exception:  # noqa: BLE001 - nunca filtrar token/URL en errores
        return False


def handle_update(
    db: Session,
    update: dict,
    *,
    reply: Callable[[str, str], bool] | None = None,
) -> dict:
    """Procesa un update de Telegram. Devuelve la accion, sin datos de cuenta."""
    message = update.get("message") if isinstance(update, dict) else None
    if not isinstance(message, dict):
        return {"action": "ignored"}
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    chat_id = str(chat.get("id") or "")
    text = str(message.get("text") or "").strip()
    if chat.get("type") != "private" or not chat_id.isdigit() or str(sender.get("id")) != chat_id:
        return {"action": "ignored_non_private"}
    command, _, argument = text.partition(" ")
    command = command.split("@", 1)[0].lower()
    argument = argument.strip()

    def answer(body: str) -> None:
        if reply is not None:
            reply(chat_id, body)

    if command in ("/start", "/help"):
        answer(HELP)
        return {"action": "help"}
    if command == "/prefs":
        answer(
            "Tipos de aviso, silencio nocturno, techo horario y resumen diario "
            "se cambian en GerarAI → Ajustes → Conexiones → Telegram."
        )
        return {"action": "prefs"}
    if command == "/link":
        if not _TOKEN_RE.match(argument):
            answer("Código no válido. Genera uno nuevo en Ajustes → Conexiones.")
            return {"action": "link_rejected"}
        try:
            telegram_link.receive_bot_link(db, argument, chat_id)
        except HTTPException:
            answer("Código usado o caducado. Genera uno nuevo en Ajustes → Conexiones.")
            return {"action": "link_rejected"}
        answer(
            "Chat recibido. Confirma la vinculación en GerarAI → Ajustes → "
            "Conexiones; hasta entonces no se envía ningún aviso."
        )
        return {"action": "link_received"}
    if command in ("/unlink", "/stop"):
        removed = telegram_link.unlink_by_chat(db, chat_id)
        answer(
            "Chat desvinculado y avisos apagados." if removed
            else "Este chat no estaba vinculado."
        )
        return {"action": "unlinked" if removed else "unlink_noop"}
    answer(HELP)
    return {"action": "help"}
