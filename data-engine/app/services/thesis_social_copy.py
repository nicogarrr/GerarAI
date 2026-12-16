"""Textos propios de Comunidad. Nunca traducimos el cuerpo de un usuario."""
from __future__ import annotations

from app.core.i18n import current_language_is_english


def message(es: str, en: str) -> str:
    return en if current_language_is_english() else es


def public_alias(username: str | None) -> str | None:
    """El valor temporal de un alias liberado es interno, no un nombre público."""
    return username if username and not username.startswith("~") else None


# La base conserva el título en castellano. El idioma de la bandeja cambia
# en cada lectura sin guardar una traducción ni modificar la notificación.
UNAVAILABLE = {
    "Una tesis que seguías ya no está publicada": "A thesis you followed is no longer published",
    "Un comentario que seguías ya no está disponible": "A comment you followed is no longer available",
    "Un mensaje del foro ya no está disponible": "A forum post is no longer available",
    "Una propuesta ya no está disponible": "A proposal is no longer available",
}


def notice_title(kind: str, ticker: str, *, author: str | None = None,
                 version: int | None = None, status: str | None = None,
                 english: bool = False) -> str:
    author = public_alias(author)
    if kind == "thesis_update":
        return (f"New version of the {ticker} thesis (v{version})" if english else
                f"Nueva versión de la tesis de {ticker} (v{version})")
    if kind == "author_thesis":
        if not author:
            unavailable = "Una tesis que seguías ya no está publicada"
            return UNAVAILABLE[unavailable] if english else unavailable
        return (f"@{author} published the {ticker} thesis (v{version})" if english else
                f"@{author} publicó la tesis de {ticker} (v{version})")
    if kind == "author_comment":
        if english:
            return f"{author or 'An investor you follow'} commented on the {ticker} thesis"
        return f"{author or 'Un inversor que sigues'} comentó la tesis de {ticker}"
    if kind in ("author_forum_post", "forum_reply"):
        who = f"@{author}" if author else ("An investor" if english else "Un inversor")
        if kind == "forum_reply":
            return (f"{who} replied to your post in the {ticker} forum" if english else
                    f"{who} respondió a tu mensaje en el foro de {ticker}")
        return (f"{who} posted in the {ticker} forum" if english else
                f"{who} escribió en el foro de {ticker}")
    if kind == "proposal_received":
        return (f"Suggested improvement to the {ticker} thesis" if english else
                f"Propuesta de mejora para la tesis de {ticker}")
    if kind == "proposal_decided":
        if english:
            return f"Your proposal for {ticker} was {status}"
        verb = "aceptada" if status == "accepted" else "rechazada"
        return f"Tu propuesta para {ticker} fue {verb}"
    raise ValueError("Tipo de aviso desconocido")
