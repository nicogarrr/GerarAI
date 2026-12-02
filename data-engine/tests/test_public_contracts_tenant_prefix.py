"""#6331: aislamiento de tenant en el script y frontera del prefijo.

El filtro explicito ThesisVersion.tenant_id es la segunda capa de defensa: el
listener global se quita para que el mutante que lo borra sea visible.
La frontera del prefijo: hasta 2 palabras extra casa, 3 no (<=2 -> <=5 muere).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base
from app.services.public_contracts_service import company_match_basis

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "enrich_contract_catalysts.py"


@pytest.fixture
def script_module():
    spec = importlib.util.spec_from_file_location("enrich_contract_catalysts_tenant_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def explicit_scope_only():
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="T", industry="T", company_type="stock", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _thesis(tenant_id: int, company_id: int, version: int, status: str = "published") -> ThesisVersion:
    return ThesisVersion(
        tenant_id=tenant_id, company_id=company_id, version=version, status=status,
        thesis_markdown="# Tesis", executive_summary="Resumen",
    )


def test_latest_by_company_status_excluye_otros_tenants(script_module, explicit_scope_only):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id="t1", name="Uno"), Tenant(id=2, external_id="t2", name="Dos")])
        db.flush()
        shared = _company(db, "SHR")
        ajena = _company(db, "AJN")
        # La version mas alta de la empresa compartida es del tenant 1: si el
        # filtro explicito cae, el order by version desc la pone primera.
        db.add_all([
            _thesis(1, shared.id, 5),
            _thesis(2, shared.id, 1),
            _thesis(1, ajena.id, 1),
        ])
        db.commit()
        latest = script_module._latest_by_company_status(db, 2, None)
        assert (ajena.id, "published") not in latest
        thesis, _company_row = latest[(shared.id, "published")]
        assert thesis.tenant_id == 2
        assert thesis.version == 1
    engine.dispose()


def test_prefijo_dos_palabras_extra_casa():
    # "gmbh" no es forma juridica reconocida: el nucleo queda con +2 palabras.
    assert company_match_basis("Acme Robotics Inc", "Acme Robotics Deutschland GmbH") == "prefix"


def test_prefijo_tres_palabras_extra_no_casa():
    assert company_match_basis("Acme Robotics Inc", "Acme Robotics Deutschland GmbH Berlin") is None


def test_prefijo_exige_mismo_comienzo():
    # Longitud +0/+2 pero otro comienzo: no casa nunca (reserva del auditor).
    assert company_match_basis("Acme Robotics Inc", "Xacme Robotics") is None
    assert company_match_basis("Acme Robotics Inc", "Xacme Robotics Deutschland GmbH") is None
