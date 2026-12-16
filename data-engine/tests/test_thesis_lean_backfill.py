"""Backfill del sello Lean para tesis ya publicadas.

Núcleo falso inyectado (mismo contrato que ``thesis_lean``): aquí se
prueba la tanda —idempotencia, registro de fallos deterministas, parada
sin compilador, cursor, dry-run y que no se republica ni se toca
``updated_at``—, no el compilador, que ya cubre
``test_thesis_lean_seal_gate.py`` con Lean real cuando está disponible.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import AuditLog, Base, Company, ThesisVersion
from app.services.thesis_lean_backfill import (
    AUDIT_NOT_SEALED,
    AUDIT_SEALED,
    backfill_published_lean_seals,
)
from app.services.thesis_lean_seal import lean_seal_of

SOURCE = "theorem tesis_ok : True := trivial\n"
SHA = hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
SETTINGS = SimpleNamespace(thesis_lean_seal_enabled=True, thesis_lean_timeout_seconds=15.0)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _thesis(db: Session, *, status: str = "published", valuation_basis=None) -> ThesisVersion:
    ticker = f"B{uuid4().hex[:8].upper()}"
    company = Company(
        ticker=ticker, name="Backfill Test", exchange="TEST", currency="EUR",
        sector="Tech", industry="Software", company_type="operating_company",
        valuation_model="standard_dcf", factor_tags=[],
    )
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=1, status=status, rating="watch",
        thesis_markdown="# Tesis", executive_summary="Resumen.",
        hypothesis="Hipótesis.", valuation_basis=valuation_basis,
    )
    db.add(thesis)
    db.commit()
    db.refresh(thesis)
    return thesis


def _core(*, outcomes: dict[int, str] | None = None):
    """Doble del núcleo: outcome por thesis_id vía el ticker no; por orden.

    ``outcomes`` mapea version->resultado no sirve con varias tesis v1, así
    que el doble decide por el id codificado en ``inp``: from_thesis_version
    guarda el id y verify consulta ``outcomes``. Resultados: ``ok``,
    ``decide`` (determinista), ``env`` (sin binario), ``timeout``,
    ``none`` (no formalizable).
    """
    outcomes = outcomes or {}
    calls = {"verify": 0}

    def from_thesis_version(thesis, ticker):
        if outcomes.get(thesis.id) == "none":
            return None
        return SimpleNamespace(
            ticker=ticker, version=thesis.version, thesis_id=thesis.id,
            evidence_identity=f"ev-{thesis.id}",
        )

    def verify(source, timeout=None):
        assert timeout is not None and 0 < timeout <= 30
        calls["verify"] += 1
        # El id viaja en la fuente falsa que genera generate_lean_source.
        thesis_id = int(source.rsplit(":", 1)[1])
        outcome = outcomes.get(thesis_id, "ok")
        if outcome == "ok":
            return SimpleNamespace(compiled=True, sha256=SHA, error=None, lean_version="4.36.0")
        errors = {
            "decide": "decide proved the proposition false",
            "env": "Lean no instalado en este entorno (sin sello).",
            "timeout": "Lean supero 15 s (sin sello).",
        }
        return SimpleNamespace(compiled=False, sha256=SHA, error=errors[outcome], lean_version=None)

    def seal_payload(inp, verification):
        if not verification.compiled:
            return None
        return {
            "sha256": verification.sha256,
            "lean_version": verification.lean_version,
            "verified_at": "2026-12-16T07:30:00+00:00",
            "evidence_identity": inp.evidence_identity,
            "ticker": inp.ticker,
            "version": inp.version,
            "label_es": "Aritmética y lógica verificadas, supuestos a la vista (Lean 4)",
        }

    core = SimpleNamespace(
        from_thesis_version=from_thesis_version,
        generate_lean_source=lambda inp: f"{SOURCE}:{inp.thesis_id}",
        verify_lean_source=verify,
        seal_payload=seal_payload,
        bounded_timeout=lambda t: max(0.1, min(float(t), 30.0)),
        evidence_identity=lambda inp: inp.evidence_identity,
    )
    return core, calls


def _run(db, core, **kwargs):
    return backfill_published_lean_seals(db, core=core, settings=SETTINGS, **kwargs)


def _audit(db, action):
    return db.scalars(select(AuditLog).where(AuditLog.action == action)).all()


def test_sella_publicada_sin_republicar_ni_tocar_updated_at(db):
    thesis = _thesis(db, valuation_basis={"currency": "EUR"})
    thesis.updated_at = datetime.now(UTC) - timedelta(days=30)
    db.commit()
    updated_before = thesis.updated_at
    core, calls = _core()

    report = _run(db, core)

    assert report["sealed"] == 1 and calls["verify"] == 1
    db.refresh(thesis)
    assert thesis.status == "published" and thesis.version == 1
    assert thesis.valuation_basis["currency"] == "EUR"
    assert lean_seal_of(thesis)["sha256"] == SHA
    # El contenido no cambió: la fecha de la tesis no se rejuvenece.
    assert thesis.updated_at.replace(tzinfo=UTC) == updated_before.replace(tzinfo=UTC)
    rows = _audit(db, AUDIT_SEALED)
    assert len(rows) == 1 and rows[0].resource_id == str(thesis.id)


def test_idempotente_segunda_pasada_no_recompila(db):
    _thesis(db)
    core, calls = _core()
    assert _run(db, core)["sealed"] == 1
    report = _run(db, core)
    assert report["already_sealed"] == 1 and report["sealed"] == 0
    assert calls["verify"] == 1  # la segunda pasada no compila


def test_no_compila_queda_sin_sello_registrado_y_no_se_recompila(db):
    thesis = _thesis(db)
    core, calls = _core(outcomes={thesis.id: "decide"})

    report = _run(db, core)
    assert report["not_sealed_deterministic"] == 1 and report["sealed"] == 0
    db.refresh(thesis)
    assert lean_seal_of(thesis) is None and thesis.status == "published"
    rows = _audit(db, AUDIT_NOT_SEALED)
    assert len(rows) == 1
    assert rows[0].after_state["evidence_identity"] == f"ev-{thesis.id}"
    assert "decide" in rows[0].after_state["reason"]

    report = _run(db, core)
    assert report["skipped_known_failure"] == 1
    assert calls["verify"] == 1  # mismo fallo, mismas cifras: no recompila
    assert len(_audit(db, AUDIT_NOT_SEALED)) == 1


def test_sin_compilador_detiene_la_tanda_y_no_avanza_cursor(db):
    first = _thesis(db)
    second = _thesis(db)
    core, calls = _core(outcomes={first.id: "env"})

    report = _run(db, core)

    assert report["environment_unavailable"] is True
    assert report["scanned"] == 1 and calls["verify"] == 1
    # El cursor no pasa de la tesis fallida: al arreglar el entorno se reintenta.
    assert report["next_after_id"] == 0
    assert _audit(db, AUDIT_NOT_SEALED) == []
    db.refresh(second)
    assert lean_seal_of(second) is None


def test_timeout_es_transitorio_y_la_tanda_sigue(db):
    slow = _thesis(db)
    _thesis(db)
    core, _calls = _core(outcomes={slow.id: "timeout"})

    report = _run(db, core)

    assert report["not_sealed_transient"] == 1 and report["sealed"] == 1
    assert _audit(db, AUDIT_NOT_SEALED) == []  # no definitivo: se reintenta


def test_dry_run_inventaria_sin_compilar_ni_escribir(db):
    _thesis(db)
    _thesis(db, valuation_basis={"lean_seal": {"sha256": SHA}})
    none_thesis = _thesis(db)
    core, calls = _core(outcomes={none_thesis.id: "none"})

    report = _run(db, core, dry_run=True)

    assert report["scanned"] == 3
    assert report["would_seal_attempt"] == 1
    assert report["already_sealed"] == 1
    assert report["not_formalizable"] == 1
    assert calls["verify"] == 0
    assert _audit(db, AUDIT_SEALED) == []


def test_solo_publicadas_y_cursor_por_tandas(db):
    _thesis(db, status="final")
    first = _thesis(db)
    second = _thesis(db)
    core, _calls = _core()

    report = _run(db, core, limit=1)
    assert report["scanned"] == 1 and report["sealed"] == 1
    assert report["next_after_id"] == first.id

    report = _run(db, core, limit=1, after_id=report["next_after_id"])
    assert report["scanned"] == 1 and report["sealed"] == 1
    assert report["next_after_id"] == second.id

    report = _run(db, core, after_id=report["next_after_id"])
    assert report["scanned"] == 0


def test_sello_apagado_no_escribe(db):
    thesis = _thesis(db)
    core, calls = _core()
    report = backfill_published_lean_seals(
        db, core=core,
        settings=SimpleNamespace(thesis_lean_seal_enabled=False, thesis_lean_timeout_seconds=15.0),
    )
    assert report["seal_disabled"] is True and report["scanned"] == 0
    assert calls["verify"] == 0
    db.refresh(thesis)
    assert lean_seal_of(thesis) is None


def test_cifras_cambian_durante_compilacion_no_se_adjunta_sello(db):
    thesis = _thesis(db)
    core, _calls = _core()
    real_verify = core.verify_lean_source

    def verify_y_muta(source, timeout=None):
        # Otro proceso cambia la evidencia mientras Lean compila.
        row = db.get(ThesisVersion, thesis.id)
        row.valuation_basis = {"currency": "USD"}
        db.commit()
        return real_verify(source, timeout=timeout)

    core.verify_lean_source = verify_y_muta
    # La identidad fresca difiere: el doble la deriva de valuation_basis.
    real_from = core.from_thesis_version

    def from_con_moneda(row, ticker):
        inp = real_from(row, ticker)
        basis = row.valuation_basis if isinstance(row.valuation_basis, dict) else {}
        inp.evidence_identity = f"ev-{row.id}-{basis.get('currency', 'EUR')}"
        return inp

    core.from_thesis_version = from_con_moneda

    report = _run(db, core)

    assert report["stale_skipped"] == 1 and report["sealed"] == 0
    db.refresh(thesis)
    assert lean_seal_of(thesis) is None
    assert _audit(db, AUDIT_SEALED) == []
