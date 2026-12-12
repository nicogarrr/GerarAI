"""Envio de alertas por correo SMTP (stdlib: smtplib + email.message).

Canal "email" del outbox de alertas (NotificationService). Sin SMTP_HOST,
SMTP_FROM o ALERT_EMAIL_TO el canal sigue cayendo al webhook de correo, como
antes. El resultado se clasifica con la misma semantica del outbox:

* ``delivered``: el servidor acepto el mensaje (si rechazo a parte de los
  destinatarios se anota cuantos en ``error``).
* ``pending``: la conexion nunca se establecio (rechazada, DNS, timeout al
  conectar): no salio nada y el reconciliador puede reintentar sin riesgo.
* ``failed``: rechazo permanente (credenciales, respuesta 5xx, STARTTLS no
  soportado, error TLS): reintentar el mismo envio solo repite el rechazo.
* ``throttled``: respuesta 4xx (el servidor pide esperar).
* ``unknown``: timeout o corte una vez iniciada la sesion SMTP: el servidor
  pudo aceptar el mensaje, asi que nunca se reintenta en caliente.

Nunca se registra la contrasena ni el cuerpo: el error persistido es solo la
clase de la excepcion (y el codigo SMTP cuando lo hay).
"""

from __future__ import annotations

import math
import smtplib
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape
from typing import Any
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class EmailContent:
    subject: str
    text: str
    html: str | None = None


def recipients(settings: Any) -> list[str]:
    raw = getattr(settings, "alert_email_to", None) or ""
    seen: list[str] = []
    for part in str(raw).replace(";", ",").split(","):
        address = part.strip()
        if address and address not in seen:
            seen.append(address)
    return seen


def smtp_configured(settings: Any) -> bool:
    """True si hay servidor, remitente y al menos un destinatario."""
    return bool(
        (getattr(settings, "smtp_host", None) or "").strip()
        and (getattr(settings, "smtp_from", None) or "").strip()
        and recipients(settings)
    )


def smtp_host_configured(settings: Any) -> bool:
    """True con solo servidor y remitente: basta para enviar a un destinatario
    propio (correo por usuario), sin la lista global ALERT_EMAIL_TO."""
    return bool(
        (getattr(settings, "smtp_host", None) or "").strip()
        and (getattr(settings, "smtp_from", None) or "").strip()
    )


def build_message(
    settings: Any, content: EmailContent, *, to: list[str] | None = None
) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = content.subject
    message["From"] = str(settings.smtp_from).strip()
    message["To"] = ", ".join(recipients(settings) if to is None else to)
    message["Date"] = formatdate(localtime=False, usegmt=True)
    domain = str(settings.smtp_from).rsplit("@", 1)[-1].strip(" >") or None
    message["Message-ID"] = make_msgid(domain=domain)
    message.set_content(content.text)
    if content.html:
        message.add_alternative(content.html, subtype="html")
    return message


def _result(status: str, error: str | None = None) -> dict:
    return {"status": status, "error": error}


def _classify(exc: BaseException, *, session_started: bool) -> dict:
    name = type(exc).__name__
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return _result("failed", f"{name} {exc.smtp_code}")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return _result("failed", name)
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return _result("failed", name)
    if isinstance(exc, smtplib.SMTPConnectError):
        # El servidor contesto al conectar con un codigo de error: no salio nada.
        return _result("pending", f"{name} {exc.smtp_code}")
    if isinstance(exc, smtplib.SMTPResponseException):
        code = int(exc.smtp_code or 0)
        if 400 <= code < 500:
            return _result("throttled", f"{name} {code}")
        if code >= 500:
            return _result("failed", f"{name} {code}")
        return _result("unknown", f"{name} {code}")
    if isinstance(exc, ssl.SSLError):
        return _result("failed", name)
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return _result("unknown" if session_started else "pending", name)
    if isinstance(exc, TimeoutError):
        return _result("unknown" if session_started else "pending", name)
    if isinstance(exc, (ConnectionRefusedError, socket.gaierror)) and not session_started:
        return _result("pending", name)
    if isinstance(exc, OSError) and not session_started:
        return _result("pending", name)
    return _result("unknown", name)


SmtpFactory = Callable[..., smtplib.SMTP]


def send_email(
    settings: Any,
    content: EmailContent,
    *,
    to: list[str] | None = None,
    smtp_factory: SmtpFactory | None = None,
    smtp_ssl_factory: SmtpFactory | None = None,
) -> dict:
    """Envia ``content``. Devuelve ``{"status", "error"}``.

    Sin ``to`` va a la lista global ALERT_EMAIL_TO (comportamiento de
    siempre). Con ``to`` sale a ESAS direcciones y solo a esas (correo por
    usuario: una alerta, un destinatario, nunca la lista global ni la
    direccion de otro usuario).

    No lanza: cualquier excepcion se clasifica. Las factorias son inyectables
    para los tests (por defecto ``smtplib.SMTP`` / ``smtplib.SMTP_SSL``).
    """
    if to is None:
        if not smtp_configured(settings):
            return _result("not_configured", "SMTP sin configurar")
        targets = recipients(settings)
    else:
        targets = [address.strip() for address in to if address and address.strip()]
        if not targets or not smtp_host_configured(settings):
            return _result("not_configured", "SMTP sin configurar")
    host = str(settings.smtp_host).strip()
    try:
        port = int(settings.smtp_port)
        timeout = float(settings.smtp_timeout_seconds)
        if not 1 <= port <= 65535 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(f"port={port!r} timeout={timeout!r} fuera de rango")
    except (TypeError, ValueError) as exc:
        # Config malformada (una env con texto en SMTP_PORT o el timeout):
        # el docstring promete no lanzar, y reintentar no sanea la config,
        # asi que se clasifica como failed, como la autenticacion.
        return _result("failed", f"SMTP config invalida: {type(exc).__name__}: {exc}")
    use_ssl = bool(settings.smtp_ssl)
    message = build_message(settings, content, to=None if to is None else targets)
    session_started = False
    client: smtplib.SMTP | None = None
    try:
        if use_ssl:
            factory = smtp_ssl_factory or smtplib.SMTP_SSL
            client = factory(host, port, timeout=timeout, context=ssl.create_default_context())
        else:
            factory = smtp_factory or smtplib.SMTP
            client = factory(host, port, timeout=timeout)
        client.ehlo()
        if not use_ssl and settings.smtp_starttls:
            client.starttls(context=ssl.create_default_context())
            client.ehlo()
        username = (settings.smtp_username or "").strip()
        if username:
            client.login(username, settings.smtp_password or "")
        # A partir de aqui el servidor puede haber aceptado el mensaje aunque
        # la respuesta no llegue: cualquier corte es ambiguo.
        session_started = True
        refused = client.send_message(message)
    except Exception as exc:  # noqa: BLE001 - se clasifica, nunca se propaga
        outcome = _classify(exc, session_started=session_started)
    else:
        outcome = _result(
            "delivered",
            f"Rechazados {len(refused)} destinatarios" if refused else None,
        )
    finally:
        if client is not None:
            try:
                client.quit()
            except Exception:  # noqa: BLE001 - el cierre no cambia el resultado
                try:
                    client.close()
                except Exception:  # noqa: BLE001
                    pass
    return outcome


def generic_alert_content(payload: dict) -> EmailContent:
    """Correo sencillo para alertas sin plantilla propia."""
    from html import escape

    severity = str(payload.get("severity") or "").upper()
    en = payload.get("language") == "en"
    title = str(payload.get("title") or ("Alert" if en else "Alerta"))
    message = str(payload.get("message") or "")
    ticker = payload.get("ticker")
    footer = "Open GerarAI to see the alert details." if en else "Abre GerarAI para ver el detalle de la alerta."
    subject = f"[GerarAI] {title}"
    # Enlace directo al aviso (tesis afectada o bandeja), fuente y cita
    # exacta: solo si el payload los trae; sin APP_URL no se inventa dominio.
    deep_link = payload.get("deep_link")
    deep_link = deep_link if isinstance(deep_link, str) and deep_link.startswith(("http://", "https://")) else None
    source_url = payload.get("source_url")
    source_url = source_url if isinstance(source_url, str) and source_url.startswith(("http://", "https://")) else None
    quote = payload.get("exact_quote")
    quote = quote.strip() if isinstance(quote, str) and quote.strip() else None
    thesis_types = {"thesis_broken", "claim_contradicted", "thesis_invalidation", "thesis_invalidation_filing"}
    cta_label = ("See affected thesis" if en else "Ver tesis afectada") \
        if payload.get("type") in thesis_types else ("Open in GerarAI" if en else "Abrir en GerarAI")
    lines = [f"[{severity}] {title}", "", message]
    if ticker:
        lines += ["", f"Ticker: {ticker}"]
    if quote:
        lines += ["", f"{'Exact quote' if en else 'Cita exacta'}: «{quote}»"]
    if source_url:
        lines += ["", f"{'Source' if en else 'Fuente'}: {source_url}"]
    if deep_link:
        lines += ["", f"{cta_label}: {deep_link}"]
    lines += ["", footer]
    html = (
        "<div style=\"font-family:Arial,Helvetica,sans-serif;color:#111\">"
        f"<p style=\"font-size:12px;color:#555\">{escape(severity)}</p>"
        f"<h2 style=\"margin:0 0 8px\">{escape(title)}</h2>"
        f"<p style=\"white-space:pre-line\">{escape(message)}</p>"
        + (f"<p>Ticker: <strong>{escape(str(ticker))}</strong></p>" if ticker else "")
        + (f"<blockquote style=\"margin:12px 0;padding:8px 12px;border-left:3px solid #14b8a6\">"
           f"{escape(quote)}</blockquote>" if quote else "")
        + (f"<p>{'Source' if en else 'Fuente'}: <a href=\"{escape(source_url, quote=True)}\">"
           f"{escape(source_url)}</a></p>" if source_url else "")
        + (f"<p><a href=\"{escape(deep_link, quote=True)}\">{escape(cta_label)}</a></p>" if deep_link else "")
        + f"<p style=\"font-size:12px;color:#555\">{escape(footer)}</p>"
        "</div>"
    )
    return EmailContent(subject=subject[:250], text="\n".join(lines), html=html)


_MONTHS_ES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MADRID = ZoneInfo("Europe/Madrid")

# Paleta real de la app (app/globals.css, tema dark-only): el correo no
# inventa una identidad distinta. Superficies, tinta y estados son los mismos
# tokens que ve el usuario en la ficha.
_BG = "#0a0a0b"
_SURFACE_1 = "#101010"
_SURFACE_2 = "#18181b"
_BORDER = "#27272a"
_TEXT = "#d4d4d8"
_MUTED = "#a1a1aa"
_HEADING = "#fafafa"
_TEAL = "#14b8a6"
_GOOD = "#5eead4"
_BAD = "#fca5a5"


def _fmt_day(value: object, en: bool) -> str:
    try:
        day = date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return ""
    months = _MONTHS_EN if en else _MONTHS_ES
    return f"{day.day} {months[day.month - 1]} {day.year}"


def _fmt_madrid(value: object, en: bool) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        local = parsed.astimezone(_MADRID)
    except (TypeError, ValueError):
        return ""
    return f"{_fmt_day(local.date(), en)}, {local:%H:%M}"


def _fmt_pct(value: object) -> str | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return f"{number:+.2f}".replace(".", ",") + " %"


def _tone(value: object) -> str:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return _MUTED
    if number > 0:
        return _GOOD
    if number < 0:
        return _BAD
    return _MUTED


def digest_email_content(payload: dict) -> EmailContent:
    """Correo del resumen diario: cabecera de marca, tabla de posiciones y CTA.

    El cuerpo de texto sigue siendo el mensaje completo (fallback y clientes
    sin HTML). El HTML no inventa cifras: solo pinta `digest_items`; si no
    llegan, cae al mensaje en párrafos con el mismo marco visual.
    """
    en = payload.get("language") == "en"
    title = str(payload.get("title") or ("Daily portfolio summary" if en else "Resumen diario de tu cartera"))
    message = str(payload.get("message") or "")
    digest_date = _fmt_day(payload.get("digest_date"), en)
    generated = _fmt_madrid(payload.get("digest_generated_at"), en)
    coverage = str(payload.get("digest_coverage") or payload.get("coverage") or "").strip()
    app_url = str(payload.get("app_url") or "").strip().rstrip("/")
    cta_url = f"{app_url}/inicio" if app_url else ""
    items = payload.get("digest_items")
    rows: list[tuple[str, object, str]] = []
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            ticker = str(item.get("ticker") or "").strip().upper()
            if not ticker:
                continue
            rows.append((ticker, item.get("pct", item.get("price_change_pct")), str(item.get("status") or "")))

    available = [(ticker, pct) for ticker, pct, status in rows if status == "disponible" and _fmt_pct(pct) is not None]
    up = sum(1 for _ticker, pct in available if float(pct) > 0)  # type: ignore[arg-type]
    down = sum(1 for _ticker, pct in available if float(pct) < 0)  # type: ignore[arg-type]
    total = len(rows)
    summary = (
        f"{len(available)} de {total} posiciones con variación: {up} suben, {down} bajan."
        if en is False else
        f"{len(available)} of {total} positions with a change: {up} up, {down} down."
    )
    if not rows:
        summary = message

    subtitle = " · ".join(part for part in (digest_date, f"{total} {'posiciones' if not en else 'positions'}" if total else "") if part)
    eyebrow = "GERARAI"
    heading = "Resumen diario" if not en else "Daily summary"
    footnote = (
        f"Variaciones del valor con cierres ajustados de yfinance al {digest_date or 'cierre'}, no el P&L de tu posición. "
        f"Cartera medida al generar el resumen ({generated or 'fecha no disponible'}, hora de Madrid); "
        "movimientos posteriores no incluidos."
        if not en else
        f"Value changes from yfinance adjusted closes at {digest_date or 'the close'}, not your position's P&L. "
        f"Portfolio measured when the summary was generated ({generated or 'date unavailable'}, Madrid time); "
        "later moves are not included."
    )
    # La cobertura ya se ve como badge en la cabecera; el pie solo lleva el
    # metodo y la hora de medicion.

    row_html = []
    for ticker, pct, status in rows:
        pct_text = _fmt_pct(pct)
        if status != "disponible" or pct_text is None:
            value = "sin datos" if not en else "no data"
            color = _MUTED
        else:
            value = pct_text
            color = _tone(pct)
        row_html.append(
            "<tr>"
            f"<td style=\"padding:13px 0;border-top:1px solid {_BORDER};font-size:15px;font-weight:700;color:{_HEADING};letter-spacing:.02em;\">{escape(ticker)}</td>"
            f"<td align=\"right\" style=\"padding:13px 0;border-top:1px solid {_BORDER};font-size:15px;font-weight:700;color:{color};font-variant-numeric:tabular-nums;\">{escape(value)}</td>"
            "</tr>"
        )
    table = (
        "<table role=\"presentation\" width=\"100%\" cellpadding=\"0\" cellspacing=\"0\" style=\"border-collapse:collapse;\">"
        + "".join(row_html)
        + "</table>"
        if row_html else
        f"<p style=\"margin:0;font-size:15px;line-height:1.7;color:{_TEXT};\">{escape(message).replace(chr(10), '<br>')}</p>"
    )
    coverage_badge = (
        f"<span style=\"display:inline-block;margin-top:12px;border:1px solid {_BORDER};background:{_SURFACE_2};"
        f"color:{_GOOD};padding:4px 10px;border-radius:999px;font-size:11px;font-weight:700;\">"
        f"{'Coverage' if en else 'Cobertura'}: {escape(coverage)}</span>"
        if coverage else ""
    )
    cta = (
        f"<a href=\"{escape(cta_url, quote=True)}\" style=\"display:inline-block;background:{_TEAL};color:{_BG};"
        "text-decoration:none;padding:12px 20px;border-radius:8px;font-size:14px;font-weight:700;\">"
        f"{'Open my portfolio' if en else 'Abrir mi cartera'}</a>"
        if cta_url else ""
    )
    html = f"""<!doctype html>
<html lang="{'en' if en else 'es'}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark"><meta name="supported-color-schemes" content="dark"><title>{escape(title)}</title></head>
<body style="margin:0;padding:0;background:{_BG};font-family:ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif;color:{_TEXT};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{escape(summary)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_BG};padding:24px 12px;">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;background:{_SURFACE_1};border:1px solid {_BORDER};border-radius:12px;overflow:hidden;">
<tr><td style="height:3px;background:{_TEAL};font-size:0;line-height:0;">&nbsp;</td></tr>
<tr><td style="background:{_SURFACE_1};padding:24px 28px 20px;">
<div style="font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:{_GOOD};font-weight:700;">{eyebrow}</div>
<h1 style="margin:8px 0 0;font-size:25px;line-height:1.25;color:{_HEADING};font-weight:700;">{heading}</h1>
<p style="margin:7px 0 0;font-size:14px;line-height:1.5;color:{_MUTED};">{escape(subtitle)}</p>
{coverage_badge}
</td></tr>
<tr><td style="padding:20px 28px 4px;">
<p style="margin:0;font-size:16px;line-height:1.6;color:{_TEXT};font-weight:600;">{escape(summary)}</p>
</td></tr>
<tr><td style="padding:18px 28px 2px;">
<p style="margin:0 0 2px;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:{_MUTED};font-weight:700;">{'Positions' if en else 'Posiciones'}</p>
{table}
</td></tr>
<tr><td style="padding:22px 28px 26px;">{cta}</td></tr>
<tr><td style="background:{_SURFACE_2};border-top:1px solid {_BORDER};padding:16px 28px;font-size:12px;line-height:1.65;color:{_MUTED};">{escape(footnote)}</td></tr>
</table>
<p style="max-width:600px;margin:12px auto 0;font-size:11px;line-height:1.5;color:{_MUTED};text-align:center;">GerarAI · {'Educational tool, not financial advice.' if en else 'Herramienta educativa, no asesoramiento financiero.'}</p>
</td></tr></table>
</body></html>"""
    text = message
    if cta_url:
        text += f"\n\n{'Open my portfolio' if en else 'Abrir mi cartera'}: {cta_url}"
    subject = title if title.startswith("[GerarAI]") else f"[GerarAI] {title}"
    return EmailContent(subject=subject[:250], text=text, html=html)
