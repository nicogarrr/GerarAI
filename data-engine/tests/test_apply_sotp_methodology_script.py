"""scripts/apply_sotp_methodology.py: accion manual, dry-run por defecto, sin red."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, FinancialFact, Tenant
from app.services.sotp_methodology_service import METHODOLOGY_SOURCE_TYPE
from tests.test_sotp_methodology_rklb import _company, _seed

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "apply_sotp_methodology.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("apply_sotp_methodology_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False, expire_on_commit=False) as session:
        tenant = Tenant(external_id="t-sotp", name="t")
        session.add(tenant)
        session.commit()
        session.info["test_tenant"] = tenant.id
        session.info.pop("tenant_id", None)
        yield session


def _methodology_count(db) -> int:
    return len(db.scalars(
        select(FinancialFact).where(FinancialFact.source_type == METHODOLOGY_SOURCE_TYPE)
    ).all())


def _ready(db):
    # Los datos nacen en el tenant (como en prod); la sesion llega al script sin tenant.
    db.info["tenant_id"] = db.info["test_tenant"]
    company = _company(db)
    _seed(db, company)
    db.info.pop("tenant_id", None)
    return company


def test_dry_run_por_defecto_calcula_y_deshace(db, script):
    _ready(db)
    out = script.run(db, tenant_id=db.info["test_tenant"], ticker="rklb", confirm=False)
    assert out["ok"] and out["dry_run"] is True and len(out["written"]) == 5
    assert _methodology_count(db) == 0


def test_confirm_escribe_y_repetir_no_duplica(db, script):
    _ready(db)
    tid = db.info["test_tenant"]
    first = script.run(db, tenant_id=tid, ticker="RKLB", confirm=True)
    assert first["dry_run"] is False and len(first["written"]) == 5
    assert _methodology_count(db) == 5
    again = script.run(db, tenant_id=tid, ticker="RKLB", confirm=True)
    assert again["written"] == [] and _methodology_count(db) == 5


def test_ticker_sin_metodologia_no_toca_nada(db, script):
    _ready(db)
    out = script.run(db, tenant_id=db.info["test_tenant"], ticker="KKR", confirm=True)
    assert out["ok"] is False and "sin metodologia" in out["error"]
    assert _methodology_count(db) == 0


def test_tenant_inexistente_y_empresa_inexistente(db, script):
    assert script.run(db, tenant_id=9999, ticker="RKLB", confirm=True)["ok"] is False
    out = script.run(db, tenant_id=db.info["test_tenant"], ticker="RKLB", confirm=True)
    assert out["ok"] is False and "no existe" in out["error"]
    assert db.scalar(select(Company).where(Company.ticker == "RKLB")) is None


def test_no_esta_enganchado_a_workers():
    root = Path(__file__).resolve().parent.parent
    users = [
        str(p.relative_to(root))
        for p in list((root / "app").rglob("*.py")) + list((root / "scripts").glob("*.py"))
        if "apply_sotp_methodology" in p.read_text(encoding="utf-8", errors="ignore")
        and p.name not in {"apply_sotp_methodology.py", "sotp_methodology_service.py"}
    ]
    assert users == []


def test_el_script_fija_el_tenant_de_la_sesion(db, script):
    _ready(db)
    assert "tenant_id" not in db.info
    script.run(db, tenant_id=db.info["test_tenant"], ticker="RKLB", confirm=False)
    assert db.info["tenant_id"] == db.info["test_tenant"]
