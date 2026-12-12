"""A24 tesis viva: derivar hitos de todo lo declarado, no solo de una clave.

Catalizadores con description/when e invalidation_criteria en texto libre
quedaban fuera de derive_watch_items; la puerta de completitud no contaba
due_date como fecha. Todo tras los flags existentes (apagados por defecto).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisVersion
from app.services.thesis_completeness import _milestones_block
from app.services.thesis_watch import derive_watch_items


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _thesis(db, **over):
    company = Company(
        ticker="A24X", name="A24X", exchange="NASDAQ", currency="USD",
        sector="Industrials", industry="Space", company_type="operating",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=1, status="published",
        thesis_markdown="# Tesis", executive_summary="Resumen", rating="watch",
        **over,
    )
    db.add(thesis)
    db.commit()
    return thesis


def test_catalizador_description_when_e_invalidacion_texto_libre(db):
    thesis = _thesis(
        db,
        catalysts=[{"description": "Lanzamiento comercial en Q2 2027", "when": "2027-Q2"}],
        invalidation_criteria=["Si el margen bruto cae por debajo del 10 % en 2027"],
    )
    items = derive_watch_items(db, thesis, force=True)
    kinds = {item.kind for item in items}
    assert "lanzamiento" in kinds
    assert "metrica" in kinds
    launch = next(i for i in items if i.kind == "lanzamiento")
    assert launch.expected_window == "2027-Q2"


def test_sin_declarado_no_se_inventa(db):
    thesis = _thesis(db, catalysts=[], invalidation_criteria=[])
    assert derive_watch_items(db, thesis, force=True) == []


def test_puerta_cuenta_due_date_como_fecha(db):
    thesis = _thesis(db, catalysts=[{"title": "Resultados", "due_date": "2027-02-01"}])
    block = _milestones_block(db, thesis, [])
    assert block.present is True
    assert "1/1" in block.detail_es
