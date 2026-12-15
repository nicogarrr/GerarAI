"""Audio de la tesis: texto plano del memo -> sidecar TTS local (Piper, EUR 0).

El sidecar TTS desplegado (`cavaai-tts`, nombre historico de servicio)
sintetiza una tesis a la vez y cachea el mp3 por clave. La clave lleva ticker,
version, estado y el dia del ultimo dato: si cambian
los datos (otro dia) el audio se regenera; ademas el sidecar caduca el mp3 a las 24 h. Aqui solo se prepara el texto y se habla con el sidecar; no
hay LLM ni proveedores de pago.
"""
from __future__ import annotations

import os
import re

import httpx

TTS_URL = os.environ.get("TTS_URL", "http://cavaai-tts:8080").rstrip("/")
_TIMEOUT = httpx.Timeout(10.0, connect=3.0)
MAX_CHARS = 60000

_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_FENCE = re.compile(r"```.*?```", re.S)

# Aviso legal hablado: el memo lo cierra siempre y el audio no puede perderlo
# por el corte de MAX_CHARS.
_DISCLAIMER_SPOKEN = (
    "Documento informativo de investigación. "
    "No es asesoramiento financiero ni recomendación de compra o venta."
)
# Linea EXACTA con la que build_memo_markdown cierra el memo. Acoplamiento
# deliberado: si el memo cambia su redaccion, el audio simplemente anade el
# aviso hablado propio (nunca se queda sin aviso).
_DISCLAIMER_MEMO_LINE = (
    "Documento informativo de investigación. "
    "NO es asesoramiento financiero ni recomendación de compra o venta."
)


def memo_to_speech_text(markdown: str, *, ticker: str, version: int) -> str:
    """Markdown del memo -> parrafos hablables (sin sintaxis ni tablas)."""
    text = _FENCE.sub(" ", markdown or "")
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or set(line) <= set("-|: "):
            continue
        if line.startswith("|"):
            continue
        line = _LINK.sub(r"\1", line)
        line = re.sub(r"^[#>\-*+\s]+", "", line)
        line = re.sub(r"[*_`]+", "", line).strip()
        if len(line) >= 2:
            lines.append(line)
    head = f"Tesis de {ticker.upper()}, versión {version}."
    text = "\n".join([head, *lines])
    if len(text) <= MAX_CHARS:
        return text
    # Corte en borde de palabra (no a media palabra) y el aviso legal siempre
    # al final: un audio truncado sin él leería la tesis sin la advertencia.
    budget = MAX_CHARS - len(_DISCLAIMER_SPOKEN) - 1
    cut = text[:budget]
    last_space = cut.rfind(" ")
    if last_space > 0:
        cut = cut[:last_space]
    cut = cut.rstrip()
    if cut.endswith(_DISCLAIMER_MEMO_LINE):
        # El aviso propio del memo sobrevivio ENTERO como cierre: no se duplica.
        return cut
    # Un aviso se reconoce como SUFIJO completo, nunca como dos subfrases en
    # cualquier parte del cuerpo: una cita del cuerpo que las mencione no
    # sustituye al aviso final.
    idx = cut.rfind("Documento informativo")
    if idx != -1:
        tail = cut[idx:]
        if _DISCLAIMER_MEMO_LINE.startswith(tail):
            # Resto PARCIAL del aviso real al final («...investigación. NO»
            # suelto): es un prefijo de la linea del aviso. Fuera; «Documento»
            # va tras un espacio, el nuevo corte tambien queda en borde de
            # palabra. Una cita del cuerpo NO es prefijo de la linea y se
            # conserva como contenido.
            cut = cut[:idx].rstrip()
    return f"{cut} {_DISCLAIMER_SPOKEN}"


_FORMAT = "f3"  # subir al cambiar memo_to_speech_text para invalidar la cache


# Limite de longitud de clave del sidecar TTS (tts_sidecar/server.py KEY_RE).
KEY_MAX_LEN = 80


def audio_key(
    ticker: str,
    version: int,
    speech_text: str = "",
    *,
    tenant_id: int | None,
    draft: bool = False,
    data_day: str = "nd",
) -> str:
    """Clave estable: ticker + version + estado + dia del ultimo dato + formato + tenant.

    No depende del texto (el memo lleva datos vivos y su hash cambiaba entre
    llamadas). ``data_day`` (YYYYMMDD) cambia solo cuando llegan datos de otro
    dia, asi que el audio no queda con cifras viejas indefinidamente.

    ``tenant_id`` es obligatorio: las tesis son de cada tenant y cada uno
    numera sus versiones desde 1, asi que sin el tenant dos usuarios con la v1
    del mismo ticker compartian clave y el segundo recibia el mp3 locutado con
    la tesis del primero. ``None`` (sesion sin tenant, solo dev/test) es su
    propio espacio, nunca el de un tenant real.
    """
    safe = re.sub(r"[^A-Za-z0-9]", "", ticker.upper())[:20] or "X"
    day = re.sub(r"[^0-9a-z]", "", str(data_day).lower())[:8] or "nd"
    owner = f"t{int(tenant_id)}" if tenant_id is not None else "tnone"
    return f"{safe}-v{int(version)}-{'d' if draft else 'p'}-{day}-{_FORMAT}-{owner}"


def data_day(latest_data_at) -> str:
    return latest_data_at.strftime("%Y%m%d") if latest_data_at is not None else "nd"


def status_info(key: str) -> dict:
    """{state, generated_at?}: generated_at (ISO UTC) cuando el mp3 esta listo."""
    try:
        resp = httpx.get(f"{TTS_URL}/status/{key}", timeout=_TIMEOUT)
        resp.raise_for_status()
        body = resp.json()
    except (httpx.HTTPError, ValueError):
        return {"state": "unavailable"}
    # Only the sidecar's explicit response can confirm missing audio. An
    # empty/unknown response must not offer to start another synthesis.
    state = body.get("state") if isinstance(body, dict) else None
    if not isinstance(state, str):
        return {"state": "unavailable"}
    if state.startswith("error:") and state[6:].isidentifier():
        state = "error"
    if state not in {"ready", "pending", "missing", "error", "unavailable"}:
        return {"state": "unavailable"}
    info = {"state": state}
    generated_at = body.get("generated_at")
    if state == "ready" and isinstance(generated_at, str) and generated_at:
        info["generated_at"] = generated_at
    return info


def status(key: str) -> str:
    """ready | pending | missing | unavailable | error"""
    try:
        resp = httpx.get(f"{TTS_URL}/status/{key}", timeout=_TIMEOUT)
        resp.raise_for_status()
        state = str(resp.json().get("state") or "missing")
    except (httpx.HTTPError, ValueError):
        return "unavailable"
    return "error" if state.startswith("error") else state


def start(key: str, speech_text: str) -> str:
    """Encola la sintesis (idempotente). Devuelve el estado resultante."""
    try:
        resp = httpx.post(f"{TTS_URL}/tts/{key}", json={"text": speech_text}, timeout=_TIMEOUT)
        resp.raise_for_status()
        return str(resp.json().get("state") or "pending")
    except (httpx.HTTPError, ValueError):
        return "unavailable"


def fetch_mp3(key: str) -> bytes | None:
    try:
        resp = httpx.get(f"{TTS_URL}/audio/{key}", timeout=httpx.Timeout(60.0, connect=3.0))
        if resp.status_code != 200:
            return None
        return resp.content
    except httpx.HTTPError:
        return None
