"""Visibilidad del contenido demo y de prueba (E2E) de Comunidad.

El seed demo (``demo_*`` / ``[DEMO]``) y el contenido de cuentas de
prueba (``e2e_*`` / ``[E2E]`` / títulos «E2E …») existen para probar
Comunidad poblada, no para presentarla: con cero usuarios reales, la
demo etiquetada era toda la comunidad que veía una persona real y
lastró el re-test como pueblo fantasma. Por defecto ese contenido no
sale en feed, recientes, descubrimiento, biblioteca de listas,
comentarios, bandeja ni enlaces directos (detalle de tesis o perfil),
y nunca cuenta en contadores: la beta se presenta vacía y honesta.
Lo propio siempre se ve, para poder revocarlo o seguir probando.

Opt-in claro para staging/demo: ``COMMUNITY_DEMO_VISIBLE=1`` lo vuelve
a mostrar etiquetado y tras la actividad real. El seed no se borra
desde aquí ni en silencio; limpiarlo en producción es decisión de su
dueño con ``scripts/seed_community_demo.py --cleanup --apply``.
"""
from __future__ import annotations

import os
import re

from sqlalchemy import and_, func, or_


def demo_visible() -> bool:
    """True solo con opt-in expreso del despliegue (staging/demo)."""
    return os.environ.get("COMMUNITY_DEMO_VISIBLE", "").strip().lower() in (
        "1", "true", "yes", "on")


_TEST_FIRST_SEGMENTS = ("prueba", "test", "testing")


def is_demo_author(author: str | None) -> bool:
    """Alias de seed/prueba por segmentos, no solo por prefijo.

    ``demo_lucia`` y ``e2e_bot`` ya se ocultaban, pero la cuenta de
    prueba real ``prueba_e2e_gerarai`` salía como identidad normal en
    feed, descubrir, seguidos y biblioteca de listas. Segmento exacto
    ``demo``/``e2e`` en cualquier posición, o primer segmento
    ``prueba``/``test``/``testing``. «democracia» y «testigo» no: el
    segmento tiene que ser la palabra entera."""
    lowered = (author or "").strip().lower().lstrip("@")
    segments = [seg for seg in re.split(r"[_-]+", lowered) if seg]
    if not segments:
        return False
    return (any(seg in ("demo", "e2e") for seg in segments)
            or segments[0] in _TEST_FIRST_SEGMENTS)


def is_demo_title(title: str | None) -> bool:
    """Título de prueba aunque lo firme una cuenta real, con espacios
    delante incluidos: « [E2E] …» también es una prueba."""
    lowered = (title or "").strip().lower()
    return lowered == "e2e" or lowered.startswith(
        ("[demo]", "[e2e]", "e2e ", "e2e:", "e2e-"))


def is_demo_body(body: str | None) -> bool:
    """Cuerpo de prueba: mismo contrato que el título, no solo corchetes
    («E2E probando…» en un comentario también se ocultaba mal)."""
    return is_demo_title(body)


def not_demo_author(column):
    """Autor real: ni seed demo ni cuenta de prueba. Sin autor (alias
    aparcado) no es demo."""
    lowered = func.lower(func.trim(column))
    # Mismo contrato por segmentos que is_demo_author, en SQL: demo/e2e
    # como segmento en cualquier posición y prueba/test/testing solo
    # al principio. Sin esto, «prueba_e2e_*» se colaba en cada lista
    # que filtra por autor (feed, descubrir, listas, bandeja).
    patterns = []
    for token in ("demo", "e2e"):
        patterns += [f"{token}\\_%", f"{token}-%",
                     f"%\\_{token}\\_%", f"%\\_{token}",
                     f"%-{token}-%", f"%-{token}"]
    for token in _TEST_FIRST_SEGMENTS:
        patterns += [f"{token}\\_%", f"{token}-%"]
    return or_(
        column.is_(None),
        and_(
            lowered.notin_(("demo", "e2e", *_TEST_FIRST_SEGMENTS)),
            *(~lowered.like(pattern, escape="\\") for pattern in patterns),
        ),
    )


def not_demo_title(column):
    """Título real: ni ``[DEMO]``/``[E2E]`` ni «E2E …» de una prueba
    hecha con una cuenta real, que el filtro por autor no caza."""
    lowered = func.lower(func.trim(column))
    return or_(
        column.is_(None),
        and_(
            ~lowered.like("[demo]%"),
            ~lowered.like("[e2e]%"),
            lowered != "e2e",
            ~lowered.like("e2e %"),
            ~lowered.like("e2e:%"),
            ~lowered.like("e2e-%"),
        ),
    )


def not_demo_body(column):
    """Cuerpo real: mismo contrato que el título."""
    return not_demo_title(column)
