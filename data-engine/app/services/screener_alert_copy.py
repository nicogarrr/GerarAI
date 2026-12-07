"""Textos del aviso agregado de nuevas coincidencias de un screener guardado.

Modulo puro: recibe el diccionario ``screen`` que el servicio guarda en
``ResearchAlert.metadata_["screen"]`` y devuelve texto. Un aviso por
screener y dia, no uno por empresa: el titulo nombra la empresa cuando es
una sola y cuenta cuantas son cuando son varias; el mensaje lista los
tickers (hasta ``MAX_LISTED``, el resto se resume).

``language`` ("es" por defecto) es el idioma guardado del usuario al disparar
la alerta; con "en" todo el texto sale en ingles y el espanol no cambia.
"""

from __future__ import annotations

from html import escape
from typing import Any

from app.services.email_delivery import EmailContent

DISCLAIMER = "Apoyo a la decisión, no asesoramiento financiero."
DISCLAIMER_EN = "Decision support, not financial advice."

# Empresas listadas por ticker antes de resumir el resto ("y N más").
MAX_LISTED = 10


def _en(language: str | None) -> bool:
    return language == "en"


def _tickers(screen: dict[str, Any]) -> list[str]:
    raw = screen.get("tickers") or []
    return [str(ticker) for ticker in raw if str(ticker).strip()]


def _total(screen: dict[str, Any]) -> int:
    try:
        total = int(screen.get("total_new") or 0)
    except (TypeError, ValueError):
        total = 0
    return total if total > 0 else len(_tickers(screen))


def title(screen: dict[str, Any], language: str = "es") -> str:
    """Titular del aviso: una empresa se nombra, varias se cuentan."""
    name = str(screen.get("screen_name") or "")
    total = _total(screen)
    tickers = _tickers(screen)
    if total == 1 and tickers:
        if _en(language):
            return f"{tickers[0]} entered your screen {name}"
        return f"{tickers[0]} ha entrado en tu screener {name}"
    if _en(language):
        return f"{total} companies entered your screen {name}"
    return f"{total} empresas han entrado en tu screener {name}"


def listed_lines(screen: dict[str, Any], language: str = "es") -> list[str]:
    """Tickers visibles del aviso; el resto se resume en una linea."""
    tickers = _tickers(screen)
    total = _total(screen)
    listed = tickers[:MAX_LISTED]
    hidden = total - len(listed)
    if hidden > 0:
        if _en(language):
            listed.append(f"and {hidden} more")
        else:
            listed.append(f"y {hidden} más")
    return listed


def message_text(screen: dict[str, Any], language: str = "es") -> str:
    en = _en(language)
    lines = [title(screen, language), ""]
    lines += listed_lines(screen, language)
    lines += [
        "",
        (
            "They matched the saved screen in the daily refresh."
            if en
            else "Coinciden con el screener guardado en el refresco diario."
        ),
        "",
        DISCLAIMER_EN if en else DISCLAIMER,
    ]
    return "\n".join(lines)


def email_content(screen: dict[str, Any], language: str = "es") -> EmailContent:
    en = _en(language)
    headline = title(screen, language)
    items_html = "".join(
        f"<li style=\"margin:2px 0\">{escape(line)}</li>"
        for line in listed_lines(screen, language)
    )
    note = (
        "They matched the saved screen in the daily refresh."
        if en
        else "Coinciden con el screener guardado en el refresco diario."
    )
    html = (
        f"<!doctype html><html lang=\"{'en' if en else 'es'}\"><body style=\"margin:0;background:#0b0b0f\">"
        "<div style=\"max-width:560px;margin:0 auto;padding:24px;font-family:Arial,Helvetica,sans-serif;"
        "background:#ffffff;color:#111\">"
        f"<h1 style=\"font-size:22px;margin:0 0 4px\">{escape(headline)}</h1>"
        f"<ul style=\"margin:12px 0;padding-left:20px;font-size:15px\">{items_html}</ul>"
        f"<p style=\"font-size:13px;color:#555\">{escape(note)}</p>"
        f"<p style=\"font-size:11px;color:#777;margin:20px 0 0\">{escape(DISCLAIMER_EN if en else DISCLAIMER)}</p>"
        "</div></body></html>"
    )
    return EmailContent(subject=headline[:250], text=message_text(screen, language), html=html)
