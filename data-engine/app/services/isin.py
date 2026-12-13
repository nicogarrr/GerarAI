"""ISIN canonico (ISO 6166): unica validacion de identidad compartida.

Un ISIN solo es canonico si tiene 12 caracteres (pais ISO de 2 letras,
NSIN alfanumerico de 9 y digito de control) y el digito de control Luhn
sobre las letras expandidas (A=10..Z=35) cuadra. Cualquier otra cosa
--truncado tipo ``US001``, checksum cambiado, placeholder de proveedor--
no es un ISIN: es un dato desconocido y debe viajar como ``None``,
nunca guardarse como identidad canonica que luego comparan resolver,
backfill de Company, modelo 720 e ingestas por ISIN.

Modulo puro (sin BD ni red) para que lo reutilicen la referencia de
instrumentos y el dry-run de identidad offline sin arrastrar SQLAlchemy.
"""

from __future__ import annotations

import re

_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def is_valid_isin(value: object) -> bool:
    """True solo si ``value`` ya es un ISIN canonico exacto (mayusculas)."""
    if not isinstance(value, str) or _ISIN_RE.fullmatch(value) is None:
        return False
    digits = "".join(str(int(char, 36)) for char in value)
    total = 0
    for index, digit in enumerate(reversed(digits)):
        number = int(digit) * (2 if index % 2 else 1)
        total += number // 10 + number % 10
    return total % 10 == 0


def canonical_isin(value: object) -> str | None:
    """Forma canonica de un ISIN de proveedor, o None si no es un ISIN.

    Normaliza solo presentacion (espacios y caja); no corrige ni completa
    digitos. Un valor invalido devuelve None: desconocido honesto, nunca
    un ISIN inventado ni uno truncado guardado como identidad.
    """
    if not isinstance(value, str):
        return None
    cleaned = value.strip().upper().replace(" ", "")
    return cleaned if is_valid_isin(cleaned) else None


__all__ = ["canonical_isin", "is_valid_isin"]
