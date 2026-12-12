"""Sello Lean 4 (Fase 1) y puerta de publicación (Fase 2) en la aprobación.

El núcleo ``app.services.thesis_lean`` se sustituye por un doble con el
contrato acordado (from_thesis_version / generate_lean_source /
verify_lean_source / seal_payload / publication_gate_decision): aquí se
prueba el cableado en ``apply_approval_decision`` —único punto de
publicación—, el bloque aditivo del memo y el endpoint de descarga, sin
compilar Lean de verdad (eso lo prueba el núcleo).
"""

from __future__ import annotations

import hashlib
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisVersion
from app.services import thesis_approval_service as approval
from app.services.thesis_lean_seal import lean_seal_lines, lean_seal_of
from app.services.thesis_memo import build_memo_markdown

SOURCE = "theorem tesis_ok : True := trivial\n"
SHA = hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()


def _fake_core(*, compiled: bool):
    def verify(source: str):
        return SimpleNamespace(
            compiled=compiled,
            sha256=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            error=None if compiled else "decide proved the proposition false",
            duration_ms=700,
            lean_version="4.36.0",
        )

    def seal_payload(inp, verification):
        if not verification.compiled:
            return None
        return {
            "sha256": verification.sha256,
            "lean_version": verification.lean_version,
            "compiled_at": "2026-12-12T18:00:00+00:00",
            "source": SOURCE,
        }

    def gate(verification, gate_enabled):
        if not gate_enabled:
            return True, None
        if verification is not None and verification.compiled:
            return True, None
        return False, "la tesis no compiló en Lean 4"

    return SimpleNamespace(
        from_thesis_version=lambda thesis, ticker: {"ticker": ticker},
        generate_lean_source=lambda inp: SOURCE,
        verify_lean_source=verify,
        seal_payload=seal_payload,
        publication_gate_decision=gate,
    )


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _thesis(db: Session, *, valuation_basis=None) -> tuple[Company, ThesisVersion]:
    ticker = f"L{uuid4().hex[:8].upper()}"
    company = Company(
        ticker=ticker, name="Lean Test", exchange="TEST", currency="EUR",
        sector="Tech", industry="Software", company_type="operating_company",
        valuation_model="standard_dcf", factor_tags=[],
    )
    db.add(company)
    db.flush()
    # Modelo publicable: sin él la puerta de publicación retiene la tesis
    # (memo archivado / endpoint 404), como en producción.
    from app.models import FundamentalModelVersion

    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="test",
        algorithm_version="test", framework_key="dcf", horizon_years=10,
        status="ok", publishable=True, input_fingerprint="input",
        forecast_fingerprint="forecast", market_snapshot_fingerprint="market",
        valuation_snapshot_fingerprint="valuation",
    ))
    thesis = ThesisVersion(
        company_id=company.id, version=1, status="final", rating="watch",
        thesis_markdown="# Tesis", executive_summary="Resumen de prueba.",
        hypothesis="Hipótesis de prueba.",
        valuation_basis=valuation_basis,
    )
    db.add(thesis)
    db.commit()
    db.refresh(thesis)
    return company, thesis


def _install(monkeypatch, *, compiled: bool, seal: bool, gate: bool):
    core = _fake_core(compiled=compiled)
    monkeypatch.setitem(sys.modules, "app.services.thesis_lean", core)
    import app.services as services_pkg

    monkeypatch.setattr(services_pkg, "thesis_lean", core, raising=False)
    monkeypatch.setattr(
        approval,
        "get_settings",
        lambda: SimpleNamespace(
            thesis_lean_seal_enabled=seal, thesis_lean_gate_enabled=gate
        ),
    )


def test_flags_apagados_publica_sin_sello_ni_nucleo(db, monkeypatch):
    _company, thesis = _thesis(db)
    monkeypatch.setattr(
        approval,
        "get_settings",
        lambda: SimpleNamespace(
            thesis_lean_seal_enabled=False, thesis_lean_gate_enabled=False
        ),
    )
    out: dict = {}
    result = approval.apply_approval_decision(
        db, thesis.id, approval.DECISION_APPROVE, via="api", out=out
    )
    assert result.status == "published"
    assert lean_seal_of(result) is None
    assert "lean_seal" not in out


def test_sello_compila_se_persiste_y_publica(db, monkeypatch):
    _company, thesis = _thesis(db, valuation_basis={"engine_version": "x"})
    _install(monkeypatch, compiled=True, seal=True, gate=False)
    out: dict = {}
    result = approval.apply_approval_decision(
        db, thesis.id, approval.DECISION_APPROVE, via="api", out=out
    )
    assert result.status == "published"
    seal = lean_seal_of(result)
    assert seal is not None and seal["sha256"] == SHA
    # El resto de valuation_basis no se pierde al sellar.
    assert result.valuation_basis["engine_version"] == "x"
    assert out["lean_seal"]["status"] == "sealed"


def test_sello_no_compila_sin_puerta_publica_sin_sello_con_motivo(db, monkeypatch):
    _company, thesis = _thesis(db)
    _install(monkeypatch, compiled=False, seal=True, gate=False)
    out: dict = {}
    result = approval.apply_approval_decision(
        db, thesis.id, approval.DECISION_APPROVE, via="api", out=out
    )
    assert result.status == "published"
    assert lean_seal_of(result) is None
    assert out["lean_seal"]["status"] == "not_sealed"
    assert "decide" in out["lean_seal"]["reason"]


def test_puerta_encendida_no_compila_rechaza_sin_publicar(db, monkeypatch):
    _company, thesis = _thesis(db)
    _install(monkeypatch, compiled=False, seal=True, gate=True)
    with pytest.raises(ValueError, match="puerta Lean"):
        approval.apply_approval_decision(
            db, thesis.id, approval.DECISION_APPROVE, via="api", out={}
        )
    db.rollback()
    assert db.get(ThesisVersion, thesis.id).status == "final"


def test_puerta_encendida_compila_publica_con_sello(db, monkeypatch):
    _company, thesis = _thesis(db)
    _install(monkeypatch, compiled=True, seal=True, gate=True)
    result = approval.apply_approval_decision(
        db, thesis.id, approval.DECISION_APPROVE, via="api", out={}
    )
    assert result.status == "published"
    assert lean_seal_of(result) is not None


def test_memo_bloque_sello_solo_si_hay_sello(db):
    company, thesis = _thesis(db)
    thesis.status = "published"
    db.commit()
    assert "Sello Lean 4" not in build_memo_markdown(db, company, thesis)

    thesis.valuation_basis = {
        "lean_seal": {"sha256": SHA, "lean_version": "4.36.0", "source": SOURCE}
    }
    db.commit()
    memo = build_memo_markdown(db, company, thesis)
    assert "## Sello Lean 4" in memo
    assert SHA in memo
    assert "No prueba que los supuestos sean" in memo
    assert f"/api/thesis/{company.ticker}/lean" in memo


def test_lineas_sello_sin_datos_inventados():
    lines = lean_seal_lines({"sha256": SHA})
    assert any(SHA in line for line in lines)
    assert not any("Versión de Lean" in line for line in lines)
    assert lean_seal_of(SimpleNamespace(valuation_basis={"lean_seal": {}})) is None
    assert lean_seal_of(SimpleNamespace(valuation_basis=None)) is None


def test_endpoint_lean_404_sin_sello_y_descarga_con_sello(db):
    from app.api.routes.thesis import thesis_lean_file

    company, thesis = _thesis(db)
    thesis.status = "published"
    db.commit()
    with pytest.raises(HTTPException) as exc:
        thesis_lean_file(company.ticker, db=db)
    assert exc.value.status_code == 404

    thesis.valuation_basis = {
        "lean_seal": {"sha256": SHA, "lean_version": "4.36.0", "source": SOURCE}
    }
    db.commit()
    response = thesis_lean_file(company.ticker, db=db)
    assert response.status_code == 200
    assert response.body.decode("utf-8") == SOURCE
    assert response.headers["x-lean-sha256"] == SHA
    assert ".lean" in response.headers["content-disposition"]


def test_endpoint_lean_409_si_el_fuente_no_coincide_con_el_sello(db):
    from app.api.routes.thesis import thesis_lean_file

    company, thesis = _thesis(db)
    thesis.status = "published"
    thesis.valuation_basis = {
        "lean_seal": {"sha256": "0" * 64, "source": SOURCE}
    }
    db.commit()
    with pytest.raises(HTTPException) as exc:
        thesis_lean_file(company.ticker, db=db)
    assert exc.value.status_code == 409
