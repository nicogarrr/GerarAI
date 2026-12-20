"""Cola de principios: resumen accionable y filtro por colección.

Re-test 2026-12-20: 3.194 pendientes en 64 páginas, duplicados ES/EN y
ruido semántico sin conteo ni forma de revisar por colección. El
resumen debe contar sobre toda la cola del estado (no la página), el
filtro por colección acota la página sin borrar los conteos de las
demás, y el orden de ``proposed`` agrupa por identidad canónica para
plegar duplicados. Nada se auto-aprueba: los estados no cambian.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.knowledge import principles_page
from app.models.entities import Base, InvestmentPrinciple


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _add(db, text, *, status="proposed", collection_id=None, semantic=None, canonical=None):
    principle = InvestmentPrinciple(
        knowledge_document_id=1,
        collection_id=collection_id,
        principle=text,
        principle_fingerprint=text,
        semantic_duplicate_of_id=semantic,
        canonical_principle_id=canonical,
        category="general",
        exact_fragment=text,
        status=status,
        version=1,
        author="autor",
        confidence="0.80",
    )
    db.add(principle)
    db.commit()
    return principle


def _seed(db):
    canonical = _add(db, "canonico", collection_id=7)
    _add(db, "dup-1", collection_id=7, semantic=canonical.id, canonical=canonical.id)
    _add(db, "dup-2", collection_id=8, semantic=canonical.id, canonical=canonical.id)
    _add(db, "suelto", collection_id=8)
    _add(db, "sin-coleccion")
    _add(db, "aprobado", status="approved", collection_id=7)
    return canonical


def test_resumen_cuenta_toda_la_cola_no_solo_la_pagina(db):
    canonical = _seed(db)
    page = principles_page(status="proposed", limit=2, offset=0, db=db)
    assert page["total"] == 5
    assert page["proposed_total"] == 5
    summary = page["queue_summary"]
    assert summary["semantic_duplicate_total"] == 2
    assert summary["duplicate_group_total"] == 1
    assert summary["collection_counts"] == {"7": 2, "8": 2}
    assert summary["without_collection_total"] == 1
    # Los conteos cuadran con la cola del estado.
    assert (
        sum(summary["collection_counts"].values())
        + summary["without_collection_total"]
        == page["total"]
    )
    # Orden por identidad canónica: canónico y duplicados van contiguos
    # en la cola completa, para poder plegarlos en una sola tarjeta.
    full = principles_page(status="proposed", limit=50, offset=0, db=db)
    ids = [item["id"] for item in full["items"]]
    group_positions = sorted(ids.index(i) for i in (canonical.id, canonical.id + 1, canonical.id + 2))
    assert group_positions == list(range(group_positions[0], group_positions[0] + 3))


def test_filtro_por_coleccion_acota_pagina_sin_borrar_conteos(db):
    _seed(db)
    page = principles_page(status="proposed", collection_id=8, limit=50, offset=0, db=db)
    assert page["total"] == 2
    assert {item["collection_id"] for item in page["items"]} == {8}
    # El resumen sigue describiendo la cola entera del estado.
    assert page["queue_summary"]["collection_counts"] == {"7": 2, "8": 2}
    assert page["queue_summary"]["semantic_duplicate_total"] == 2


def test_ningun_estado_cambia_al_resumir(db):
    _seed(db)
    principles_page(status="proposed", limit=50, offset=0, db=db)
    statuses = [p.status for p in db.query(InvestmentPrinciple).all()]
    assert statuses.count("proposed") == 5
    assert statuses.count("approved") == 1
