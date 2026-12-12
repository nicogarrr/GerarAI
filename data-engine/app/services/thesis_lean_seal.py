"""Sello Lean 4 persistido de una tesis: lectura y texto visible.

El núcleo (``app.services.thesis_lean``, en paralelo) genera el fichero
``.lean``, lo compila y devuelve ``seal_payload(...)``; la publicación
(``thesis_approval_service.apply_approval_decision``) lo persiste bajo la
clave ``lean_seal`` de ``valuation_basis`` (JSON, sin migración). Este
módulo es el único lector de esa clave para memo, PDF y el endpoint de
descarga, para que las tres superficies digan lo mismo.

Honestidad del sello: Lean verifica la aritmética y la lógica de la tesis
(escenarios que suman, esperado que cuadra, invalidación derivada), NO que
los supuestos sean verdaderos. El texto visible lo dice así, nunca
«tesis probada verdadera».
"""

from __future__ import annotations

LEAN_SEAL_KEY = "lean_seal"

# Claves que el payload del núcleo puede traer; se leen con tolerancia
# (alias) porque el contrato fija la forma general, no cada nombre.
_SHA_KEYS = ("sha256", "source_sha256", "hash")
_VERSION_KEYS = ("lean_version", "version")
_COMPILED_AT_KEYS = ("compiled_at", "sealed_at", "verified_at", "created_at")
_SOURCE_KEYS = ("source", "lean_source")


def lean_seal_of(thesis: object) -> dict | None:
    """Sello persistido de la versión, o None si no hay sello válido.

    Un sello sin hash no es un sello comprobable: se trata como ausente
    (memo/PDF sin bloque, endpoint 404 honesto) en vez de pintar un
    «verificado» que nadie puede verificar.
    """
    basis = getattr(thesis, "valuation_basis", None)
    if not isinstance(basis, dict):
        return None
    seal = basis.get(LEAN_SEAL_KEY)
    if not isinstance(seal, dict) or not seal:
        return None
    if not seal_sha256(seal):
        return None
    return seal


def _first_str(seal: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = seal.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def seal_sha256(seal: dict) -> str | None:
    return _first_str(seal, _SHA_KEYS)


def seal_lean_version(seal: dict) -> str | None:
    return _first_str(seal, _VERSION_KEYS)


def seal_compiled_at(seal: dict) -> str | None:
    return _first_str(seal, _COMPILED_AT_KEYS)


def seal_source(seal: dict) -> str | None:
    for key in _SOURCE_KEYS:
        value = seal.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def lean_seal_lines(seal: dict, *, en: bool = False) -> list[str]:
    """Bloque visible del sello (memo y resumen de decisión del PDF).

    Solo datos persistidos en el sello: hash, versión de Lean y fecha de
    compilación si constan. Sin inventar ninguno.
    """
    sha = seal_sha256(seal) or ""
    version = seal_lean_version(seal)
    compiled_at = seal_compiled_at(seal)
    if en:
        lines = [
            "Lean 4 seal: the arithmetic and logic of this thesis "
            "(scenarios, expected value, invalidation) were formalised in "
            "Lean 4 and the file compiled. It does not prove the "
            "assumptions are true.",
            f"SHA-256 of the .lean file: {sha}",
        ]
        if version:
            lines.append(f"Lean version: {version}")
        if compiled_at:
            lines.append(f"Compiled at: {compiled_at}")
        return lines
    lines = [
        "Sello Lean 4: la aritmética y la lógica de esta tesis "
        "(escenarios, valor esperado e invalidación) se formalizaron en "
        "Lean 4 y el fichero compiló. No prueba que los supuestos sean "
        "verdaderos.",
        f"SHA-256 del fichero .lean: {sha}",
    ]
    if version:
        lines.append(f"Versión de Lean: {version}")
    if compiled_at:
        lines.append(f"Compilado el: {compiled_at}")
    return lines
