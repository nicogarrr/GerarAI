"""El titulo de un Document no puede superar VARCHAR(400).

Un titular de noticia real (>400 caracteres) tumbaba el INSERT de ingesta con
StringDataRightTruncation y dejaba la sesion en PendingRollback; la empresa
(HON, INSG) no se podia generar. El recorte va en el modelo para cubrir todas
las rutas de ingesta.
"""

from __future__ import annotations

from app.models import Document


def test_long_title_is_clipped_with_ellipsis():
    doc = Document(title="x" * 500, source_type="news")
    assert len(doc.title) == 400
    assert doc.title.endswith("…")
    assert doc.title[:399] == "x" * 399


def test_title_at_the_limit_is_unchanged():
    title = "y" * 400
    doc = Document(title=title, source_type="news")
    assert doc.title == title


def test_short_title_is_unchanged():
    doc = Document(title="Resultados del trimestre", source_type="news")
    assert doc.title == "Resultados del trimestre"
