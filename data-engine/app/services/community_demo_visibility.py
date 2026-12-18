"""Visibilidad del contenido demo y de prueba (E2E) de Comunidad.

El seed demo (``demo_*`` / ``[DEMO]``) y el contenido de cuentas de
prueba (``e2e_*`` / ``[E2E]`` / títulos «E2E …») existen para probar
Comunidad poblada, no para presentarla: con cero usuarios reales, la
demo etiquetada era toda la comunidad que veía una persona real y
lastró el re-test como pueblo fantasma. Por defecto ese contenido no
sale en feed, recientes, descubrimiento ni biblioteca de listas, y
nunca cuenta en contadores: la beta se presenta vacía y honesta.

Opt-in claro para staging/demo: ``COMMUNITY_DEMO_VISIBLE=1`` lo vuelve
a mostrar etiquetado y tras la actividad real. El seed no se borra
desde aquí; limpiarlo en producción es decisión de su dueño con
``scripts/seed_community_demo.py --cleanup --apply``.
"""
from __future__ import annotations

import os

from sqlalchemy import and_, func, or_


def demo_visible() -> bool:
    """True solo con opt-in expreso del despliegue (staging/demo)."""
    return os.environ.get("COMMUNITY_DEMO_VISIBLE", "").strip().lower() in (
        "1", "true", "yes", "on")


def not_demo_author(column):
    """Autor real: ni seed demo (``demo_*``) ni cuenta de prueba
    (``e2e_*``/``e2e-*``). Sin autor (alias aparcado) no es demo."""
    lowered = func.lower(column)
    return or_(
        column.is_(None),
        and_(
            ~lowered.like("demo\\_%", escape="\\"),
            ~lowered.like("e2e\\_%", escape="\\"),
            ~lowered.like("e2e-%"),
        ),
    )


def not_demo_title(column):
    """Título real: ni ``[DEMO]``/``[E2E]`` ni «E2E …» de una prueba
    hecha con una cuenta real, que el filtro por autor no caza."""
    lowered = func.lower(column)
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
    """Cuerpo de foro real: ni ``[DEMO]`` ni ``[E2E]`` al principio."""
    lowered = func.lower(column)
    return or_(
        column.is_(None),
        and_(
            ~lowered.like("[demo]%"),
            ~lowered.like("[e2e]%"),
        ),
    )
