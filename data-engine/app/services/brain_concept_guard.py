"""Guarda de precedencia conceptual compartida por las rutas en vivo.

«Qué es X» pide la definición (glosario), no un volcado de datos en vivo.
Misma lista exacta que ``brain_dividends_tool._CONCEPT_RE`` (#7575): en
español «qué es/son» y las formas de definición son inequívocas; en inglés
«what is the Fed rate?» pide la CIFRA, así que solo «what does ... mean»,
«definition of» y «meaning of» son conceptuales.
"""

from __future__ import annotations

import re

CONCEPT_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+(?:es|son|significa|quiere\s+decir)|"
    r"cu[aá]l\s+es\s+la\s+definici[oó]n\s+de|definici[oó]n\s+de|significado\s+de|"
    r"en\s+qu[eé]\s+consiste|a\s+qu[eé]\s+se\s+refiere|"
    r"what\s+does\s+[a-z][a-z\s-]*?\s+mean|definition\s+of|meaning\s+of)\b"
)


def is_conceptual(text: str) -> bool:
    """True si la pregunta es una definición pura («qué es X»)."""
    return CONCEPT_RE.search(text or "") is not None
