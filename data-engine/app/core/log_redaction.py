"""Redaccion de secretos en logs.

Los proveedores de datos reciben la clave en la query string (``apikey=``,
``token=``...). El logger INFO de httpx imprime la URL completa y las excepciones
de httpx la incluyen en su mensaje, asi que la clave acabaria legible en
``docker logs``. El filtro se instala en TODOS los handlers (los existentes y los
que se creen despues) para cubrir mensaje, args y excepcion/stack renderizados,
sea cual sea el logger de origen.
"""
from __future__ import annotations

import logging
import re

_SECRET_KEYS = (
    "apikey", "api_key", "api-key", "api_token", "key", "userid", "token", "access_token",
    "access_key", "auth_token", "refresh_token", "private_token", "app_key",
    "auth", "authorization", "secret", "client_secret", "password", "passwd", "pwd",
    "signature", "sig", "x-api-key", "x-auth-token",
)
_KEYS = "|".join(re.escape(k) for k in sorted(_SECRET_KEYS, key=len, reverse=True))
# ?apikey=VALOR / &token=VALOR (el valor llega hasta &, espacio, comilla o fin).
_QUERY_RE = re.compile(rf"(?i)([?&;](?:{_KEYS})=)[^&\s'\"<>)]+")
# Cabeceras / pares "key: valor" o "key=valor" fuera de una URL, incl. Bearer/Basic.
_HEADER_RE = re.compile(
    rf"(?i)\b((?:{_KEYS})\s*[:=]\s*)(?:(?:bearer|basic)\s+)?[^\s,;'\"&)]+"
)
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")

# Token de la ruta del feed ICS (/api/calendar/feed/gfc_<token>.ics): el secreto va
# en el PATH, no en la query, y uvicorn.access lo imprime. Se enmascara el token
# conservando metodo, ruta, estado e IP para que el log siga siendo util.
_FEED_TOKEN_RE = re.compile(r"(?i)(/api/calendar/feed/)gfc_[A-Za-z0-9_-]+(\.ics)?")
_GFC_RE = re.compile(r"\bgfc_[A-Za-z0-9_-]{16,}")
# Tokens propios con prefijo: clave API publica, enlace de tesis compartida
# y lista compartida. Van en cabecera o en el path y no casaban ningun
# patron de proveedor: acababan en claro en docker logs.
_OWN_TOKEN_RE = re.compile(
    r"\b(?:gerar_live_|gts_|gls_)[A-Za-z0-9_-]{8,}")

# Telegram embeds bot credentials in URL path segments, including /file/bot.
# Match the credential shape on any configured API host, not just api.telegram.org.
_TELEGRAM_TOKEN_RE = re.compile(r"(?i)(/bot)[0-9]+(?::|%3a)[A-Za-z0-9_-]+")


# Claves entre comillas, como salen al loguear un dict o un JSON
# (``{'api_key': 'sk-...'}``, ``"X-Finnhub-Token": "..."``): el patron de
# cabecera exige el ``:``/``=`` pegado a la clave y no las veia.
_QUOTED_KEY_RE = re.compile(
    rf"""(?i)(["'](?:[\w-]*[_-])?(?:{_KEYS})["']\s*[:=]\s*["'])[^"']+"""
)
# Variables de entorno con prefijo de proveedor (``OPENAI_API_KEY=...``):
# ``\b`` no corta dentro de ``OPENAI_API_KEY`` y el patron de cabecera no casaba.
_ENV_KEY_RE = re.compile(
    r"""(?i)\b([A-Z0-9][A-Z0-9_]*_(?:API_KEY|API_TOKEN|SECRET_KEY|SECRET|TOKEN|PASSWORD|DSN)\s*[:=]\s*["']?)[^\s,;'"&)]+"""
)
# Credenciales con forma de proveedor aunque no lleven nombre delante (mensajes
# de error de SDKs, trazas): OpenAI/Anthropic/OpenRouter, Groq, Google, GitHub, Slack.
_PROVIDER_TOKEN_RE = re.compile(
    r"\b(?:sk-(?:ant-|proj-|or-v1-)?[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{20,}"
    r"|AIza[0-9A-Za-z_-]{35}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|xox[abpr]-[A-Za-z0-9-]{10,})"
)

REDACTED = "[REDACTED]"


_ALREADY = {"redacted", "[redacted]", "***"}


def _mask(match: re.Match[str]) -> str:
    # Idempotente: un valor ya enmascarado por otra capa se deja como esta.
    tail = match.group(0)[len(match.group(1)):]
    return match.group(0) if tail.lower() in _ALREADY else match.group(1) + REDACTED


_SCHEME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+.-")


def _has_scheme_before(text: str, i: int) -> bool:
    """True si termina en ``i`` un esquema valido: letra al inicio de palabra seguida
    de letras, digitos, ``+``, ``.`` o ``-`` (lo que casaba ``\\b[a-z][a-z0-9+.-]*``)."""
    rs = i
    while rs > 0 and text[rs - 1] in _SCHEME_CHARS:
        rs -= 1
    for p in range(rs, i):
        ch = text[p]
        if not ("a" <= ch <= "z" or "A" <= ch <= "Z"):
            continue
        if p == rs:
            before = text[p - 1] if p > 0 else ""
            if not before or not (before.isalnum() or before == "_"):
                return True
        elif text[p - 1] in "+.-":
            return True
    return False


def mask_userinfo(text: str, *, keep_user: bool, redacted: str) -> str:
    """Enmascara la clave de ``esquema://usuario:clave@host`` en tiempo LINEAL.

    Sustituye a una regex con cuantificadores anidados que tardaba ~16 s con
    100 KB. Aqui cada tramo se recorre una sola vez con ``str.find`` y bucles
    que paran en el siguiente ``://``, ``:``, ``@``, ``/`` o espacio, sin
    limite de longitud de usuario ni de clave. Con ``keep_user`` se conserva
    el usuario (``esquema://usuario:REDACTED@``); si no, se descarta
    (``esquema://REDACTED@``). El usuario puede estar vacio (``redis://:clave@h``).
    Idempotente: un valor ya enmascarado no tiene ``:`` tras el usuario.
    """
    out: list[str] = []
    pos = 0  # primer caracter aun no copiado a ``out``
    search = 0
    n = len(text)
    while True:
        i = text.find("://", search)
        if i < 0:
            break
        search = i + 3
        if not _has_scheme_before(text, i):
            continue
        start = i + 3
        k = start
        while k < n and text[k] not in ":@/" and not text[k].isspace():
            k += 1
        if k >= n or text[k] != ":":
            continue
        m = k + 1
        while m < n and text[m] not in "@/" and not text[m].isspace():
            m += 1
        if m >= n or text[m] != "@" or m == k + 1:
            continue
        out.append(text[pos : (k + 1 if keep_user else start)])
        out.append(redacted + "@")
        pos = m + 1
    if not out:
        return text
    out.append(text[pos:])
    return "".join(out)


def redact_structured(text: str) -> str:
    """Claves entre comillas, variables con prefijo y credenciales con forma de proveedor."""
    text = _PROVIDER_TOKEN_RE.sub(REDACTED, text)
    text = _QUOTED_KEY_RE.sub(_mask, text)
    return _ENV_KEY_RE.sub(_mask, text)


def redact_telegram_tokens(text: str) -> str:
    """Remove bot path credentials while retaining the endpoint for diagnosis."""
    return _TELEGRAM_TOKEN_RE.sub(lambda m: m.group(1) + REDACTED, text)


def redact(text: str) -> str:
    text = redact_telegram_tokens(text)
    text = _FEED_TOKEN_RE.sub(lambda m: m.group(1) + REDACTED + (m.group(2) or ""), text)
    text = _GFC_RE.sub(REDACTED, text)
    text = _OWN_TOKEN_RE.sub(REDACTED, text)
    text = _QUERY_RE.sub(_mask, text)
    text = mask_userinfo(text, keep_user=False, redacted=REDACTED)
    text = _BEARER_RE.sub(lambda m: m.group(1) + " " + REDACTED, text)
    text = redact_structured(text)
    return _HEADER_RE.sub(_mask, text)


class SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Los args se enmascaran EN SU SITIO conservando la estructura: el
        # formateador de uvicorn.access desempaqueta 5 args
        # (cliente, metodo, ruta, version, estado); vaciarlos romperia la linea.
        if isinstance(record.args, tuple) and record.args:
            # nosemgrep: gerarai-broad-except-pass -- el redactor de logs nunca puede romper el propio logging
            try:
                masked = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
                if masked != record.args:
                    record.args = masked
            except Exception:  # noqa: BLE001
                pass
        try:
            message = record.getMessage()
        except Exception:  # un record roto no debe romper el logging
            return True
        redacted = redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        if record.exc_info:
            try:
                rendered = logging.Formatter().formatException(record.exc_info)
            except Exception:
                rendered = ""
            if rendered:
                record.exc_text = redact(rendered)
                record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


_FILTER = SecretRedactingFilter()
_installed = False


def install() -> None:
    """Idempotente: filtra handlers existentes y futuros."""
    global _installed
    if _installed:
        return
    _installed = True
    original_init = logging.Handler.__init__

    def patched_init(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        original_init(self, *args, **kwargs)
        self.addFilter(_FILTER)

    logging.Handler.__init__ = patched_init  # type: ignore[method-assign]
    for ref in list(logging._handlerList):  # noqa: SLF001 - no hay API publica
        handler = ref()
        if handler is not None and _FILTER not in handler.filters:
            handler.addFilter(_FILTER)
