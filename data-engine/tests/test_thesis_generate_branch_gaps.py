"""Huecos de rama de ThesisService._generate_atomic: dedupe por fingerprint,
firma insufficient sin savepoint, mapa de estados y trazas de narrativa.

Todo lo pesado (valoración, auditor, narrativa, grafo, red team) se dobla;
lo que se prueba es la decisión de _generate_atomic, no los colaboradores.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisVersion
from app.services import thesis_service as module
from app.services.red_team_service import RedTeamService
from app.services.thesis_evidence_service import ThesisEvidenceService
from app.services.thesis_graph_service import ThesisGraphService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str = "POOL") -> Company:
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="Industrials", industry="Distribution", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


VALUATION_OK = {
    "status": "ok",
    "publishable": False,
    "current_price": 80,
    "base_value": 100,
    "expected_value": 110,
    "margin_of_safety": 0.2,
    "trace": {},
}

VALUATION_INSUFFICIENT = {
    "status": "insufficient_data",
    "publishable": False,
    "current_price": 80,
    "missing_inputs": ["revenue"],
    "trace": {},
}


def _service(monkeypatch, valuation: dict, *, audit_passed: bool = True):
    service = module.ThesisService()
    monkeypatch.setattr(ThesisEvidenceService, "collect_stored", lambda *a: {})
    monkeypatch.setattr(module, "_prepare_thesis_experts", lambda *a, **k: None)
    monkeypatch.setattr(module.LongTermModelService, "build", lambda *a, **k: {})
    monkeypatch.setattr(service.valuation_service, "value_company", lambda *a: dict(valuation))
    monkeypatch.setattr(service.valuation_service, "persist_output", lambda *a, **k: None)
    monkeypatch.setattr(module.FinancialSnapshotBuilder, "build", lambda *a: SimpleNamespace(
        facts={}, excluded_present=[]))
    audit = SimpleNamespace(passed=audit_passed, source_coverage_score=100, unsupported_claims=[],
                            weak_claims=[], data_conflicts=[], required_fixes=[], as_dict=lambda: {})
    monkeypatch.setattr(service.auditor, "audit", lambda **k: audit)
    monkeypatch.setattr(service, "_build_claims", lambda *a: [])
    monkeypatch.setattr(service, "_render_markdown", lambda *a, **k: "# Fixture")
    monkeypatch.setattr(module, "retrieve_thesis_context", lambda *a: [])
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: None)
    monkeypatch.setattr(ThesisGraphService, "build", lambda *a, **k: None)
    monkeypatch.setattr(RedTeamService, "run", lambda *a, **k: None)
    return service


def _version_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(ThesisVersion))


def test_same_fingerprint_returns_existing_without_new_version(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert _version_count(db) == 1
    again = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1


def test_same_fingerprint_inside_savepoint_rolls_back_and_returns_existing(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    again = service.generate(db, "POOL", stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1


def test_same_insufficient_signature_without_savepoint_returns_existing(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_INSUFFICIENT)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert first.status == "insufficient_data"
    again = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1


@pytest.mark.parametrize(
    ("status", "publishable", "audit_passed", "expected"),
    [
        ("partial", False, True, "draft"),
        ("partial", False, False, "draft_failed_audit"),
        ("ok", False, False, "draft_failed_audit"),
        ("ok", False, True, "draft"),
    ],
)
def test_generation_status_follows_valuation_and_audit(db, monkeypatch, status, publishable, audit_passed, expected):
    _company(db)
    valuation = {**VALUATION_OK, "status": status, "publishable": publishable}
    service = _service(monkeypatch, valuation, audit_passed=audit_passed)
    version = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert version.status == expected


def test_deep_narrative_and_expert_inputs_are_persisted_in_basis(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: {
        "sections": [{"titulo": "Narrativa profunda", "parrafos": ["Analisis del modelo."]}],
        "model": "go-x",
        "requested_model": "go-x",
        "fallback_trail": [],
        "provider": "hy4-go-zero",
    })
    monkeypatch.setattr(module, "_expert_inputs_from_pipeline", lambda *a, **k: {"resumen": "x"})
    version = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert version.valuation_basis["expert_inputs"] == {"resumen": "x"}
    narrative = version.valuation_basis["narrative_model"]
    assert narrative["model"] == "go-x"
    assert narrative["workflow"] == "thesis_deep_narrative"


def test_same_fingerprint_with_savepoint_rolls_back_explicitly(db, monkeypatch):
    """El atajo por fingerprint debe liberar el savepoint recibido."""
    from unittest.mock import MagicMock

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    savepoint = MagicMock()
    again = service._generate_atomic(db, "POOL", savepoint=savepoint, stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1
    savepoint.rollback.assert_called_once_with()


def test_same_insufficient_signature_with_savepoint_rolls_back_explicitly(db, monkeypatch):
    """El atajo por firma insufficient tambien debe liberar el savepoint."""
    from unittest.mock import MagicMock

    _company(db)
    service = _service(monkeypatch, VALUATION_INSUFFICIENT)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert first.status == "insufficient_data"
    savepoint = MagicMock()
    again = service._generate_atomic(db, "POOL", savepoint=savepoint, stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1
    savepoint.rollback.assert_called_once_with()


def test_force_new_version_creates_new_version_even_with_same_fingerprint(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    second = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert second.id != first.id
    assert second.version == first.version + 1
    assert _version_count(db) == 2
