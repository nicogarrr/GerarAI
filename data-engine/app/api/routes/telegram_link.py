"""Private owner linking routes and separately HMAC-authenticated Asistenta relay."""
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.services import telegram_bot, telegram_preferences
from app.services import telegram_link as service

router = APIRouter()
relay_router = APIRouter()


class LinkStartOut(BaseModel):
    challenge_id: int
    command: str
    expires_at: str


class LinkStatusOut(BaseModel):
    chat_id: str | None
    confirmed: bool


class LinkConfirmIn(BaseModel):
    chat_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")


class LinkConfirmOut(BaseModel):
    chat_id: str
    verified: bool


class BotLinkIn(BaseModel):
    token: str = Field(min_length=40, max_length=64)
    chat_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    telegram_user_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    chat_type: str


@router.post("/telegram-link", response_model=LinkStartOut)
def start(db=Depends(get_db)):
    result = service.start_link(db)
    result["expires_at"] = result["expires_at"].isoformat()
    return result


@router.get("/telegram-link/{challenge_id}", response_model=LinkStatusOut)
def status(challenge_id: int, db=Depends(get_db)):
    row = service.inspect_link(db, challenge_id)
    return {"chat_id": row.candidate_chat_id, "confirmed": row.confirmed}


@router.post("/telegram-link/{challenge_id}/confirm", response_model=LinkConfirmOut)
def confirm(challenge_id: int, payload: LinkConfirmIn, db=Depends(get_db)):
    return service.confirm_link(db, challenge_id, payload.chat_id)


class RelayStatusOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str


@relay_router.post("/api/telegram/link-proof", response_model=RelayStatusOut)
async def relay(
    request: Request,
    payload: BotLinkIn,
    x_asistenta_timestamp: str = Header(default=""),
    x_asistenta_signature: str = Header(default=""),
):
    # Separate from owner auth: only the bot server knows the shared secret.
    service.verify_relay(get_settings().telegram_link_secret, await request.body(),
                         x_asistenta_timestamp, x_asistenta_signature)
    if payload.chat_type != "private" or payload.chat_id != payload.telegram_user_id:
        raise HTTPException(403, "Se requiere el chat privado del usuario del bot")
    with SessionLocal() as db:
        service.receive_bot_link(db, payload.token, payload.chat_id)
    return {"status": "received"}


class TelegramPreferenceIn(BaseModel):
    quiet_start: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    quiet_end: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    timezone: str = Field(default="Europe/Madrid", max_length=64)
    max_per_hour: int = Field(default=20, ge=1, le=200)


class TelegramPreferenceOut(BaseModel):
    quiet_start: str | None
    quiet_end: str | None
    timezone: str
    max_per_hour: int


class UnlinkOut(BaseModel):
    linked: bool
    unlinked: bool


@router.delete("/telegram-link", response_model=UnlinkOut)
def unlink(db=Depends(get_db)):
    """Desvincula el chat y apaga las suscripciones (idempotente)."""
    return service.unlink(db)


@router.get("/telegram-preferences", response_model=TelegramPreferenceOut)
def get_preferences(db=Depends(get_db)):
    tenant, user = service.require_owner(db)
    return telegram_preferences.as_dict(
        telegram_preferences.preference_for(db, tenant, user)
    )


@router.put("/telegram-preferences", response_model=TelegramPreferenceOut)
def put_preferences(payload: TelegramPreferenceIn, db=Depends(get_db)):
    tenant, user = service.require_owner(db)
    try:
        row = telegram_preferences.upsert_preference(
            db, tenant_id=tenant, user_id=user,
            quiet_start=payload.quiet_start, quiet_end=payload.quiet_end,
            timezone=payload.timezone, max_per_hour=payload.max_per_hour,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return telegram_preferences.as_dict(row)


@relay_router.post("/api/telegram/webhook", response_model=RelayStatusOut)
async def webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str = Header(default=""),
):
    """Webhook directo de Telegram (alternativa al relay de Asistenta).

    Fail-closed: sin TELEGRAM_WEBHOOK_SECRET (>=32) responde 503 y sin
    token/canal activo no se responde al chat. Solo comandos de chat
    privado; ningun dato de cuenta sale por aqui.
    """
    settings = get_settings()
    telegram_bot.verify_webhook_secret(
        getattr(settings, "telegram_webhook_secret", None),
        x_telegram_bot_api_secret_token,
    )
    try:
        update = await request.json()
    except ValueError:
        return {"status": "ignored"}
    if not isinstance(update, dict):
        return {"status": "ignored"}
    with SessionLocal() as db:
        result = telegram_bot.handle_update(
            db, update,
            reply=lambda chat_id, text: telegram_bot.send_bot_message(settings, chat_id, text),
        )
    return {"status": result["action"]}
