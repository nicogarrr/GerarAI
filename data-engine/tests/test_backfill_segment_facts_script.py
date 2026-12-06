"""scripts/backfill_segment_facts.py: accion manual, dry-run por defecto, sin red."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, Document, FinancialFact, Tenant
from tests.test_segment_facts import CIK, _fetchers, _instance

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backfill_segment_facts.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("backfill_segment_facts_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        engine, tables=[Tenant.__table__, Company.__table__, Document.__table__, FinancialFact.__table__]
    )
    with Session(engine) as session:
        tenant = Tenant(external_id="t-seg", name="t")
        session.add(tenant)
        session.commit()
        session.info["tenant_id"] = tenant.id
        session.info["test_tenant"] = tenant.id
        yield session


def _rklb(db, cik=CIK):
    company = Company(
        ticker="RKLB",
        name="Rocket Lab",
        exchange="NASDAQ",
        currency="USD",
        sector="S",
        industry="I",
        company_type="operating",
        valuation_model="sotp",
        cik=cik,
    )
    db.add(company)
    db.commit()
    return company


def _count(db) -> int:
    return len(db.scalars(select(FinancialFact)).all())


def test_dry_run_calcula_y_no_escribe(db, script):
    _rklb(db)
    fetch_json, fetch_bytes = _fetchers(_instance())
    out = script.run(
        db,
        tenant_id=db.info["test_tenant"],
        ticker="rklb",
        confirm=False,
        fetch_json=fetch_json,
        fetch_bytes=fetch_bytes,
    )
    assert out["ok"] and out["dry_run"] is True and out["facts"] == 7
    assert _count(db) == 0


def test_confirm_escribe(db, script):
    _rklb(db)
    fetch_json, fetch_bytes = _fetchers(_instance())
    out = script.run(
        db,
        tenant_id=db.info["test_tenant"],
        ticker="RKLB",
        confirm=True,
        fetch_json=fetch_json,
        fetch_bytes=fetch_bytes,
    )
    assert out["ok"] and out["dry_run"] is False and _count(db) == out["facts"] > 0


@pytest.mark.parametrize(
    ("ticker", "tenant", "cik", "error"),
    [
        ("ZZZ", None, CIK, "sin segmentos revisados"),
        ("RKLB", 999, CIK, "tenant no encontrado"),
        ("RKLB", None, "", "sin CIK"),
    ],
)
def test_rechazos_no_escriben(db, script, ticker, tenant, cik, error):
    _rklb(db, cik=cik)
    out = script.run(
        db,
        tenant_id=tenant or db.info["test_tenant"],
        ticker=ticker,
        confirm=True,
        fetch_json=lambda u: 1 / 0,
        fetch_bytes=lambda u: 1 / 0,
    )
    assert out["ok"] is False and error in out["error"] and _count(db) == 0


def test_ticker_inexistente_en_el_tenant(db, script):
    out = script.run(
        db,
        tenant_id=db.info["test_tenant"],
        ticker="RKLB",
        confirm=True,
        fetch_json=lambda u: 1 / 0,
        fetch_bytes=lambda u: 1 / 0,
    )
    assert out["ok"] is False and "no existe" in out["error"]


@pytest.mark.parametrize(("ok", "code"), [(True, 0), (False, 1)])
def test_main_pasa_los_argumentos_y_devuelve_codigo(db, script, monkeypatch, capsys, ok, code):
    import contextlib

    seen = {}

    def fake_run(session, **kwargs):
        seen.update(kwargs)
        return {"ok": ok, "error": "x"}

    monkeypatch.setattr(script, "SessionLocal", lambda: contextlib.nullcontext(db))
    monkeypatch.setattr(script, "run", fake_run)
    monkeypatch.setattr("sys.argv", ["x", "--tenant-id", "2", "--ticker", "RKLB", "--confirm"])
    assert script.main() == code
    assert seen == {"tenant_id": 2, "ticker": "RKLB", "confirm": True}
    assert '"ok"' in capsys.readouterr().out


def test_run_fija_el_tenant_en_la_sesion_y_lo_estampa(db, script):
    """Sesion nueva de CLI, sin contexto: run() fija tenant_id y los hechos lo llevan."""
    tenant_id = db.info["test_tenant"]
    _rklb(db)
    del db.info["tenant_id"]  # SessionLocal() de main() arranca sin tenant
    fetch_json, fetch_bytes = _fetchers(_instance())
    out = script.run(
        db,
        tenant_id=tenant_id,
        ticker="RKLB",
        confirm=True,
        fetch_json=fetch_json,
        fetch_bytes=fetch_bytes,
    )
    assert out["ok"] and db.info["tenant_id"] == tenant_id
    facts = db.scalars(select(FinancialFact)).all()
    assert facts and all(f.tenant_id == tenant_id for f in facts)
