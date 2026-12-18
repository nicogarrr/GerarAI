"""Visibilidad del contenido demo y de prueba (E2E) de Comunidad.

El seed demo (``demo_*`` / ``[DEMO]``) y el contenido de cuentas de
prueba (``e2e_*`` / ``[E2E]`` / títulos «E2E …») existen para probar
Comunidad poblada, no para presentarla: con cero usuarios reales, la
demo etiquetada era toda la comunidad que veía una persona real y
lastró el re-test como pueblo fantasma. Por defecto ese contenido no
sale en feed, recientes, descubrimiento, biblioteca de listas,
comentarios, bandeja ni enlaces directos (detalle de tesis o perfil),
y nunca cuenta en contadores: la beta se presenta vacía y honesta.
Tampoco se ve lo propio de prueba (listas incluidas): el usuario real
no tiene que convivir con sus listas E2E; no se borran, y con el
opt-in vuelven a verse para revocarlas o seguir probando.

Opt-in claro para staging/demo: ``COMMUNITY_DEMO_VISIBLE=1`` lo vuelve
a mostrar etiquetado y tras la actividad real. El seed no se borra
desde aquí ni en silencio; limpiarlo en producción es decisión de su
dueño con ``scripts/seed_community_demo.py --cleanup --apply``.
"""
from __future__ import annotations

import os
import re

from sqlalchemy import String, and_, cast, column, exists, func, literal, or_, select, table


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


_TEST_TITLE_WORDS = ("e2e", "demo", "prueba", "test", "testing", "qa", "smoke")


def is_demo_title(title: str | None) -> bool:
    """Título de prueba aunque lo firme una cuenta real, con espacios
    delante incluidos: « [E2E] …» también es una prueba.

    No solo e2e/demo: las listas que se crean probando con una cuenta
    real se llaman «Prueba», «Lista de prueba» o «Test 1», y salían en
    la biblioteca como contenido de verdad. Palabra de prueba entera
    al principio (con separador) o «de prueba» al final. «Test de
    estrés» y «Prueba de dividendos» son contenido real: la forma
    «test/prueba de …» no cae salvo que acabe en «de prueba»."""
    lowered = (title or "").strip().lower()
    if lowered in _TEST_TITLE_WORDS:
        return True
    if lowered.startswith(tuple(f"[{word}]" for word in _TEST_TITLE_WORDS)):
        return True
    if lowered.startswith(("test de ", "prueba de ")):
        pass  # contenido real, salvo sufijo de prueba (abajo)
    elif lowered.startswith(tuple(
            f"{word}{sep}" for word in _TEST_TITLE_WORDS
            for sep in (" ", ":", "-", "_"))):
        return True
    # «Cartera de prueba», «Lista de prueba 2»: sufijo de prueba.
    tail = lowered.rstrip("0123456789 ").rstrip()
    return tail.endswith((" de prueba", " de test", " de e2e", " de demo"))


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
    """Título real: mismo contrato que ``is_demo_title`` en SQL."""
    lowered = func.lower(func.trim(column))
    patterns = []
    for word in _TEST_TITLE_WORDS:
        patterns += [f"[{word}]%", f"{word} %", f"{word}:%",
                     f"{word}-%", f"{word}\_%"]
    patterns += ["% de prueba", "% de prueba %", "% de test",
                 "% de e2e", "% de demo"]
    return or_(
        column.is_(None),
        and_(
            # «Test de estrés» / «Prueba de dividendos»: real.
            or_(lowered.like("test de %"), lowered.like("prueba de %")),
            ~lowered.like("% de prueba", escape="\\"),
            ~lowered.like("% de prueba %", escape="\\"),
        ),
        and_(
            lowered.notin_(_TEST_TITLE_WORDS),
            *(~lowered.like(pattern, escape="\\") for pattern in patterns),
        ),
    )


def _demo_tenant_exists(tenant_id_column):
    tenants = table(
        "tenants", column("id"), column("external_id"), column("metadata"))
    metadata_text = func.lower(cast(tenants.c.metadata, String))
    return exists(select(tenants.c.id).where(
        tenants.c.id == tenant_id_column,
        or_(
            func.lower(tenants.c.external_id).like("demo-community-%"),
            func.lower(tenants.c.external_id).like("e2e-%"),
            metadata_text.like('%"demo": true%'),
            metadata_text.like('%"demo":true%'),
            metadata_text.like('%"seed": "community-demo%'),
        ),
    ))


def not_demo_tenant(tenant_id_column):
    """Tenant real: el seed demo vive en tenants ``demo-community-*``
    con ``metadata.demo``; una lista suya con autor y título limpios
    no puede salir como actividad real solo por no llevar la marca en
    el texto. Por tenant/flag, no por lista concreta."""
    return or_(tenant_id_column.is_(None),
               ~_demo_tenant_exists(tenant_id_column))


def is_demo_tenant(db, tenant_id) -> bool:
    """Mismo contrato para una fila ya leída (enlace directo, voto,
    seguir): sin tenant o tenant desconocido no es demo, como en SQL."""
    if tenant_id is None:
        return False
    return bool(db.scalar(
        select(_demo_tenant_exists(literal(tenant_id)))
        .execution_options(include_all_tenants=True)))


def not_demo_body(column):
    """Cuerpo real: mismo contrato que el título."""
    return not_demo_title(column)
