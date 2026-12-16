"""Sello Lean 4 persistido de una tesis: lectura y texto visible.

El núcleo (``app.services.thesis_lean``, en paralelo) genera el fichero
``.lean``, lo compila y devuelve ``seal_payload(...)``; la publicación
(``thesis_approval_service.apply_approval_decision``) lo persiste bajo la
clave ``lean_seal`` de ``valuation_basis`` (JSON, sin migración). Este
módulo es el único lector de esa clave para memo, PDF y el endpoint de
descarga, para que las tres superficies digan lo mismo.

Se verifica la aritmética de los escenarios, no el cumplimiento de
condiciones ni la validez de los datos o supuestos.
"""

from __future__ import annotations

import hashlib
import re

LEAN_SEAL_KEY = "lean_seal"

# Claves que el payload del núcleo puede traer; se leen con tolerancia
# (alias) porque el contrato fija la forma general, no cada nombre.
_SHA_KEYS = ("sha256", "source_sha256", "hash")
_VERSION_KEYS = ("lean_version", "version")
_COMPILED_AT_KEYS = ("compiled_at", "sealed_at", "verified_at", "created_at")
_SOURCE_KEYS = ("source", "lean_source")


def lean_seal_of(thesis: object, *, for_download: bool = False) -> dict | None:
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
    version = seal.get("version")
    # Los sellos históricos pueden llevar la versión de Lean como texto.
    if isinstance(version, (int, float)) and (
        type(version) is not int or version < 1 or version != getattr(thesis, "version", None)
    ):
        return None
    if seal.get("proof_schema", 1) not in (1, 2, 3):
        return None
    if seal.get("proof_schema") in (2, 3):
        if type(version) is not int or not _first_str(seal, ("ticker",)):
            return None
        if not re.fullmatch(r"[a-fA-F0-9]{64}", _first_str(seal, ("evidence_identity",)) or ""):
            return None
        # Descargar comprueba los bytes con el ticker resuelto en la ruta y
        # devuelve 409 si difieren. Ficha, memo y PDF no muestran en ese
        # caso un sello obsoleto. No se recompila al leer.
        if not for_download:
            from app.services.thesis_lean import from_thesis_version, generate_lean_source

            try:
                if seal.get("proof_schema") == 3:
                    # Pesos recuperados de la traza del motor: el sello los
                    # guarda y la regeneración los usa tal cual; sin ellos
                    # no hay sello comprobable.
                    probabilities = seal.get("probabilities")
                    if not isinstance(probabilities, dict):
                        return None
                    inp = from_thesis_version(
                        thesis, seal["ticker"], probabilities=probabilities,
                        probability_source=str(seal.get("probability_source") or "valuation_trace"),
                        valuation_model_id=seal.get("valuation_model_id"),
                        float_roundoff=seal.get("probability_tolerance") == "1e-15",
                    )
                else:
                    inp = from_thesis_version(thesis, seal["ticker"])
                if inp is None or inp.evidence_identity != seal["evidence_identity"]:
                    return None
                if hashlib.sha256(generate_lean_source(inp).encode()).hexdigest() != seal_sha256(seal):
                    return None
            except (ArithmeticError, AttributeError, TypeError, ValueError):
                return None
    return seal


def _first_str(seal: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = seal.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def seal_sha256(seal: dict) -> str | None:
    digest = _first_str(seal, _SHA_KEYS)
    return digest.lower() if digest and re.fullmatch(r"[a-fA-F0-9]{64}", digest) else None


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
    sha = seal_sha256(seal)
    if not sha:
        return []
    legacy = seal.get("proof_schema", 1) == 1
    recovered = seal.get("proof_schema") == 3
    version = seal_lean_version(seal)
    compiled_at = seal_compiled_at(seal)
    if en:
        lines = [
            "Lean 4 seal: scenario order, weights and weighted value "
            + ("using figures rounded to cents and weights rounded to permille. " if legacy else
               "(half-cent tolerance; floating-point weight tolerance up to 1e-15"
               + ("; weights recovered from the valuation engine trace that produced "
                  "the values, as stated in the .lean file). " if recovered else "). "))
            + "It does not verify market data, assumptions or whether an invalidation was triggered.",
            f"SHA-256 of the .lean file: {sha}",
        ]
        if version:
            lines.append(f"Lean version: {version}")
        if compiled_at:
            lines.append(f"Compiled at: {compiled_at}")
        return lines
    lines = [
        "Sello Lean 4: orden, pesos y valor ponderado de los escenarios "
        + ("con importes redondeados al céntimo y pesos al por mil. " if legacy else
           "(tolerancia de medio céntimo; hasta 1e-15 en la suma de pesos de coma flotante"
           + ("; pesos recuperados de la traza del motor que produjo los valores, "
              "como declara el fichero .lean). " if recovered else "). "))
        + "No prueba que los supuestos sean verdaderos, que las cotizaciones sean correctas "
        "ni que se haya activado una invalidación.",
        f"SHA-256 del fichero .lean: {sha}",
    ]
    if version:
        lines.append(f"Versión de Lean: {version}")
    if compiled_at:
        lines.append(f"Compilado el: {compiled_at}")
    return lines
