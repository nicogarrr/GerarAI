"""Lote seguro de backfill de Biblioteca (botón «Indexar ahora»).

El aviso de fragmentos pendientes no tenía salida en la app. El lote que
lo repara acota documentos y fragmentos a re-embeber, garantiza progreso
con un documento mayor que el tope y nunca borra el índice (eso lo hace
``backfill_missing_documents``, no ``rebuild_tenant``).
"""

from __future__ import annotations

import pytest

from app.services.rag import select_backfill_batch

CANDIDATES = [
    ("knowledge", 1, 998),
    ("knowledge", 2, 120),
    ("document", 3, 80),
    ("knowledge", 4, 50),
]


def test_sin_limites_entra_todo_en_orden():
    assert select_backfill_batch(CANDIDATES) == CANDIDATES


def test_tope_de_documentos():
    assert select_backfill_batch(CANDIDATES, limit_documents=2) == CANDIDATES[:2]


def test_tope_de_fragmentos_no_parte_documentos():
    batch = select_backfill_batch(CANDIDATES[1:], limit_chunks=200)
    assert batch == CANDIDATES[1:3]


def test_documento_mayor_que_el_tope_entra_solo_y_hace_progreso():
    # Sin esto, el documento de 998 bloquearía el lote para siempre.
    batch = select_backfill_batch(CANDIDATES, limit_chunks=300)
    assert batch == CANDIDATES[:1]


def test_limites_invalidos_rechazados():
    with pytest.raises(ValueError):
        select_backfill_batch(CANDIDATES, limit_documents=0)
    with pytest.raises(ValueError):
        select_backfill_batch(CANDIDATES, limit_chunks=0)
