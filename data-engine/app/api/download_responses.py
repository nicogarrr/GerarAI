"""Contrato OpenAPI de las descargas (ficheros, no JSON).

Auditoría de contrato 2026-12-16: 27 operaciones declaraban su 200 con
esquema ``{}`` y ``application/json`` aunque devuelven PDF, ZIP, EPUB,
MP3, ICS o texto plano. Un cliente generado desde ``openapi.json``
intentaba parsear esos ficheros como JSON y el frontend tipaba a mano
lo que el contrato no decía.

Uso en el decorador, junto a ``response_class=Response`` (sin él,
FastAPI fusiona el contenido declarado con el JSON vacío por defecto):

    @router.get(
        "/{ticker}/pdf",
        response_class=Response,
        responses=download_responses("application/pdf"),
    )

Solo declara el contrato: no cambia el cuerpo, las cabeceras ni el
código que devuelve el handler.
"""

from __future__ import annotations

from typing import Any

# Tipos que viajan como texto: esquema string sin format binary.
_TEXT_MEDIA_TYPES = frozenset({"text/calendar", "text/csv", "text/plain"})


def download_responses(*media_types: str, status_code: int = 200) -> dict[int, dict[str, Any]]:
    """``responses=`` de FastAPI para una descarga con uno o varios formatos.

    ``application/json`` (la exportación anual también sale en JSON) se
    declara como objeto libre: su forma completa la fija el payload del
    servicio, no un modelo de respuesta que filtraría campos al servir.
    """
    content: dict[str, Any] = {}
    for media_type in media_types:
        if media_type == "application/json":
            schema: dict[str, Any] = {"type": "object", "additionalProperties": True}
        elif media_type in _TEXT_MEDIA_TYPES:
            schema = {"type": "string"}
        else:
            schema = {"type": "string", "format": "binary"}
        content[media_type] = {"schema": schema}
    return {status_code: {"description": "Successful Response", "content": content}}
