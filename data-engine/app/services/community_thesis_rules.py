"""Reglas puras de la comunidad de tesis (sin BD ni red, testeables solas).

Visibilidad: ``private`` (solo autor), ``public`` (comunidad) y ``paid``
(preparada: precio fijado por el autor, pero NO se cobra ni se concede
acceso hasta que existan Stripe y revisión legal; el checkout responde
``prepared_no_charge``). La adopción copia la tesis a la biblioteca del
adoptante, así su Cerebro personal la recupera con el RAG de siempre.
"""

from __future__ import annotations

import hashlib
import re

VISIBILITIES = ("private", "public", "paid")
PAYWALL_PREPARED = "prepared_no_charge"
MAX_PRICE_CENTS = 100_000  # 1.000 EUR: tope de cordura hasta que haya pagos reales.
PER_TOLERANCE = 0.15  # 15 % de desviación antes de marcar el PER como erróneo.

# Misma forma que el frontend (lib/research/ticker-shape.ts): hasta 6
# caracteres y sufijo de mercado/clase (SAN.MC, BRK.B, BTC-USD) o
# índice/par de Yahoo (^IBEX, EURUSD=X); clase+mercado (NOVO-B.CO). «ZZZZNOPE» o «Apple Inc» no
# son símbolos: guardarlos tal cual creaba tesis y listas compartidas
# de una empresa que no existe, sin avisar a nadie.
_TICKER_SHAPE_RE = re.compile(r"^\^?[A-Z0-9]{1,6}([.\-][A-Z0-9]{1,4}){0,2}(=[A-Z])?$")


def looks_like_ticker(value: str | None) -> bool:
    return bool(_TICKER_SHAPE_RE.match((value or "").strip().upper()))


def validate_community_ticker(value: str | None) -> str | None:
    """Ticker opcional de una tesis de comunidad, normalizado o error claro."""
    ticker = (value or "").strip().upper()
    if not ticker:
        return None
    if not looks_like_ticker(ticker):
        raise ValueError(
            f"«{(value or '').strip()}» no parece un símbolo bursátil. "
            "Escribe el ticker, no el nombre de la empresa: por ejemplo "
            "AAPL o SAN.MC, o déjalo vacío.")
    return ticker

_PER_RE = re.compile(
    r"\b(?:PER|P\s*/\s*E|price[- ]to[- ]earnings)\b"
    # Año de referencia opcional («PER 2025E de 18x», «PER en 2024 era de
    # 30»): se consume como año, nunca como múltiplo.
    r"(?:\s+(?:en\s+)?20\d{2}\s*[Ee]?\b[^0-9]{0,16}?)?"
    r"[^0-9]{0,24}"
    # (?![0-9]) evita leer un año («PER en 2024») como múltiplo 202.
    r"(\d{1,3}(?:[.,]\d{1,2})?)(?![0-9])\s*(?:x|veces)?",
    re.IGNORECASE,
)


def validate_visibility_price(visibility: str, price_cents: int | None) -> tuple[str, int | None]:
    """Normaliza visibilidad/precio o lanza ValueError con mensaje para el usuario."""
    vis = (visibility or "").strip().lower()
    if vis not in VISIBILITIES:
        raise ValueError("La visibilidad debe ser privada, pública o de pago.")
    if vis == "paid":
        if price_cents is None or price_cents <= 0:
            raise ValueError("Una tesis de pago necesita un precio mayor que cero.")
        if price_cents > MAX_PRICE_CENTS:
            raise ValueError("El precio supera el máximo permitido por ahora (1.000 €).")
        return vis, int(price_cents)
    return vis, None


def can_read_full(visibility: str, *, is_owner: bool, has_entitlement: bool) -> bool:
    """Texto completo: autor siempre; pública para la comunidad; de pago solo
    con derecho concedido (hoy nadie lo obtiene pagando: no hay cobro)."""
    if is_owner:
        return True
    if visibility == "public":
        return True
    if visibility == "paid":
        return bool(has_entitlement)
    return False


def can_see_in_feed(visibility: str, *, is_owner: bool) -> bool:
    """En el feed de comunidad van públicas y de pago (estas con resumen y
    precio, sin texto); las privadas solo las ve su autor."""
    return is_owner or visibility in ("public", "paid")


def extract_per_claims(text: str) -> list[float]:
    """PER afirmados en un fragmento (``PER de 12,5x``, ``P/E 18``...)."""
    return [value for value, _ in extract_per_claim_excerpts(text)]


def extract_per_claim_excerpts(text: str) -> list[tuple[float, str]]:
    """PER afirmados con la frase que los afirma, para citarla tal cual.

    La corrección debe citar la afirmación («cotiza a un PER de 8x…»),
    no el principio del fragmento, que puede hablar de otra cosa.
    """
    claims: list[tuple[float, str]] = []
    clean = " ".join((text or "").split())
    for match in _PER_RE.finditer(clean):
        try:
            value = float(match.group(1).replace(",", "."))
        except ValueError:
            continue
        if not 1 <= value <= 500:
            continue
        start = max(clean.rfind(". ", 0, match.start()),
                    clean.rfind("; ", 0, match.start())) + 1
        end = clean.find(". ", match.end())
        sentence = clean[start: end + 1 if end != -1 else len(clean)].strip()
        claims.append((value, excerpt(sentence or match.group(0))))
    return claims


def per_correction_needed(claimed: float, actual: float | None) -> bool:
    """True si el PER de la tesis se desvía del calculado más de la tolerancia.
    Sin PER calculado no se corrige nada: nunca se inventa la cifra buena."""
    if actual is None or actual <= 0 or claimed <= 0:
        return False
    return abs(claimed - actual) / actual > PER_TOLERANCE


def correction_fingerprint(publication_id: int, kind: str, key: str) -> str:
    """Clave idempotente: re-chequear no duplica la misma corrección."""
    return hashlib.sha256(f"{publication_id}|{kind}|{key}".encode()).hexdigest()


def excerpt(text: str, limit: int = 280) -> str:
    clean = " ".join((text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"
