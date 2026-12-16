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
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.orm import Session

from app.models.entities import AuditLog, Base, Company, ThesisVersion, ValuationModel, ValuationOutput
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


def test_cambio_no_financiero_durante_lean_conserva_fecha_y_metadatos(db):
    thesis = _thesis(db, valuation_basis={"currency": "EUR"})
    core, calls = _core()
    verify = core.verify_lean_source
    revised = thesis.updated_at.replace(tzinfo=UTC) + timedelta(seconds=1)

    def verify_after_edit(source, timeout):
        with Session(db.get_bind()) as writer:
            row = writer.get(ThesisVersion, thesis.id)
            row.valuation_basis = {**row.valuation_basis, "review": {"checked": True}}
            row.updated_at = revised
            writer.commit()
        return verify(source, timeout)

    core.verify_lean_source = verify_after_edit
    report = _run(db, core)
    db.refresh(thesis)
    assert report["sealed"] == calls["verify"] == 1
    assert thesis.valuation_basis["review"] == {"checked": True}
    assert thesis.updated_at.replace(tzinfo=UTC) == revised
    assert lean_seal_of(thesis)["sha256"] == SHA


@pytest.mark.parametrize("target", ["seal", "ticker"])
def test_cambio_sin_actualizar_fecha_en_la_ventana_de_escritura_no_se_pisa(db, target):
    thesis = _thesis(db, valuation_basis={"currency": "EUR"})
    core, calls = _core()
    original = core.from_thesis_version
    other = {"sha256": "a" * 64}

    def race(row, ticker):
        result = original(row, ticker)
        if calls["verify"]:
            # SQLite ignora FOR UPDATE; ninguno de estos cambios altera updated_at.
            with Session(db.get_bind()) as writer:
                if target == "ticker":
                    writer.get(Company, row.company_id).ticker = "RENAMED"
                else:
                    writer.execute(
                        update(ThesisVersion)
                        .where(ThesisVersion.id == row.id)
                        .values(
                            valuation_basis={"currency": "EUR", "lean_seal": other},
                            updated_at=ThesisVersion.updated_at,
                        )
                    )
                writer.commit()
        return result

    core.from_thesis_version = race
    report = _run(db, core)
    db.refresh(thesis)
    assert report["stale_skipped"] == calls["verify"] == 1
    assert report["sealed"] == 0
    if target == "ticker":
        assert thesis.company.ticker == "RENAMED" and lean_seal_of(thesis) is None
    else:
        assert lean_seal_of(thesis) == other
    assert _audit(db, AUDIT_SEALED) == []


@pytest.fixture
def postgres_engine():
    """Dos conexiones reales y un esquema efímero solo en el PostgreSQL de pruebas."""
    from sqlalchemy.schema import CreateSchema, DropSchema

    from tests.test_0114_fk_ondelete import _validar_url_admin_ci
    from tests.test_alembic_chain import _url_postgres_ci

    url = _url_postgres_ci()
    if not url:
        pytest.skip("requiere el servicio PostgreSQL local de pruebas")
    _validar_url_admin_ci(url)
    schema = f"lean_{uuid4().hex}"
    engine = create_engine(url, execution_options={"schema_translate_map": {None: schema}})
    try:
        with engine.begin() as conn:
            conn.execute(CreateSchema(schema))
            Base.metadata.create_all(conn, tables=[
                Base.metadata.tables[name] for name in ("tenants", "companies", "thesis_versions", "audit_logs")
            ])
        try:
            yield engine
        finally:
            with engine.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
    finally:
        engine.dispose()


def test_postgres_no_bloquea_al_compilar_y_omite_fila_ocupada(postgres_engine):
    with Session(postgres_engine) as db, Session(postgres_engine) as writer:
        thesis = _thesis(db)
        core, calls = _core()
        verify = core.verify_lean_source
        db.execute(text("SET LOCAL lock_timeout = '500ms'"))

        def verify_while_busy(source, timeout):
            # Mientras se compila, el otro proceso debe poder reservar la fila.
            writer.execute(
                select(ThesisVersion.id).where(ThesisVersion.id == thesis.id).with_for_update(nowait=True)
            )
            return verify(source, timeout)

        core.verify_lean_source = verify_while_busy
        report = _run(db, core)
        assert report["stale_skipped"] == report["scanned"] == calls["verify"] == 1
        assert report["sealed"] == 0 and report["next_after_id"] == thesis.id
        assert _audit(db, AUDIT_SEALED) == []
        writer.rollback()
        assert _run(db, core=_core()[0])["sealed"] == 1


@pytest.mark.parametrize("target", ["thesis", "ticker"])
def test_postgres_relectura_protegida_hasta_confirmar_sello(postgres_engine, target):
    from sqlalchemy.exc import OperationalError

    with Session(postgres_engine) as db, Session(postgres_engine) as writer:
        thesis = _thesis(db, valuation_basis={"currency": "EUR"})
        core, calls = _core()
        original = core.from_thesis_version
        blocked = []
        ticker_before = thesis.company.ticker

        def race(row, ticker):
            result = original(row, ticker)
            if calls["verify"]:
                # Tanto la moneda de la tesis como el ticker pertenecen a la prueba.
                query = (
                    select(Company).where(Company.id == row.company_id)
                    if target == "ticker"
                    else select(ThesisVersion).where(ThesisVersion.id == row.id)
                )
                try:
                    other = writer.scalar(query.with_for_update(nowait=True))
                except OperationalError as exc:
                    assert exc.orig.sqlstate == "55P03"  # lock_not_available
                    writer.rollback()
                    blocked.append(row.id)
                else:
                    if target == "ticker":
                        other.ticker = "RENAMED"
                    else:
                        other.valuation_basis = {"currency": "USD"}
                    writer.commit()
            return result

        core.from_thesis_version = race
        report = _run(db, core)
        assert blocked == [thesis.id], "el segundo escritor pudo cambiar la prueba tras la relectura"
        assert report["sealed"] == calls["verify"] == 1
        db.refresh(thesis)
        assert thesis.valuation_basis["currency"] == "EUR" and thesis.company.ticker == ticker_before
        assert lean_seal_of(thesis)["sha256"] == SHA
        assert len(_audit(db, AUDIT_SEALED)) == 1


@pytest.mark.parametrize("change", ["delete", "unpublish", "rename", "malformed"])
def test_cambio_incompatible_durante_lean_no_modifica_la_fila(db, change):
    thesis = _thesis(db, valuation_basis={"currency": "EUR"})
    thesis_id = thesis.id
    core, calls = _core()
    verify = core.verify_lean_source

    def verify_after_edit(source, timeout):
        with Session(db.get_bind()) as writer:
            row = writer.get(ThesisVersion, thesis_id)
            if change == "delete":
                writer.delete(row)
            elif change == "unpublish":
                row.status = "draft"
            elif change == "rename":
                row.company.ticker = "RENAMED"
            else:
                row.valuation_basis = ["legacy"]
            writer.commit()
        return verify(source, timeout)

    core.verify_lean_source = verify_after_edit
    report = _run(db, core)
    assert report["stale_skipped"] == calls["verify"] == 1
    assert report["sealed"] == 0 and report["next_after_id"] == thesis_id
    assert _audit(db, AUDIT_SEALED) == []
    row = db.get(ThesisVersion, thesis_id)
    if change == "delete":
        assert row is None
    else:
        assert row.valuation_basis == (["legacy"] if change == "malformed" else {"currency": "EUR"})


@pytest.mark.parametrize("change", ["description", "malformed", "same", "other_seal"])
def test_revalida_los_bytes_de_la_prueba_sin_recompilar(db, monkeypatch, change):
    """Generador, identidad, sello y lectura reales; solo se simula el binario."""
    from app.services import thesis_lean as lean

    thesis = _thesis(db, valuation_basis={"currency": "EUR"})
    thesis.bear_value, thesis.base_value, thesis.bull_value = 10, 20, 30
    thesis.expected_value = 20
    thesis.scenario_probabilities = {"bear": 0.25, "base": 0.5, "bull": 0.25}
    rule = {"metric": "sales", "operator": "<", "threshold": 15, "description": "Ventas previstas"}
    thesis.invalidation_rules = [rule]
    db.commit()
    ticker = thesis.company.ticker
    before = lean.from_thesis_version(thesis, ticker)
    calls = []

    def verify(source, timeout):
        calls.append(source)
        verified = lean.LeanVerification(compiled=True, sha256=hashlib.sha256(source.encode()).hexdigest())
        with Session(db.get_bind()) as writer:
            row = writer.get(ThesisVersion, thesis.id)
            if change == "malformed":
                row.invalidation_rules = 42
            elif change == "other_seal":
                other = lean.seal_payload(before, verified)
                row.valuation_basis = {"currency": "EUR", "lean_seal": {**other, "via": "other"}}
            else:
                description = "Ventas revisadas" if change == "description" else rule["description"]
                row.invalidation_rules = [{**rule, "description": description}]
                row.executive_summary = "Narrativa revisada"
            writer.commit()
        return verified

    monkeypatch.setattr(lean, "verify_lean_source", verify)
    report = _run(db, lean)
    db.refresh(thesis)
    assert calls == [lean.generate_lean_source(before)]
    if change == "description":
        after = lean.from_thesis_version(thesis, ticker)
        assert before.evidence_identity == after.evidence_identity
        assert calls[0] != lean.generate_lean_source(after)
    if change == "same":
        assert report["sealed"] == 1 and len(_audit(db, AUDIT_SEALED)) == 1
        assert thesis.executive_summary == "Narrativa revisada"
        assert lean_seal_of(thesis)["sha256"] == hashlib.sha256(calls[0].encode()).hexdigest()
    else:
        assert report["sealed"] == 0 and not _audit(db, AUDIT_SEALED)
        if change == "other_seal":
            assert report["already_sealed"] == 1 and lean_seal_of(thesis)["via"] == "other"
        else:
            assert report["stale_skipped"] == 1 and "lean_seal" not in thesis.valuation_basis
    if change in ("same", "other_seal"):
        assert _run(db, lean)["already_sealed"] == 1
        assert len(calls) == 1


def test_postgres_retirada_y_borrado_contiguos_no_abortan_la_tanda(postgres_engine):
    with (
        Session(postgres_engine, autoflush=False, expire_on_commit=False) as db,
        Session(postgres_engine) as writer,
    ):
        rows = [_thesis(db) for _ in range(3)]
        ids = [row.id for row in rows]
        core, calls = _core()
        verify = core.verify_lean_source

        def during(source, timeout):
            if not calls["verify"]:
                # El rollback de la primera fila expira también la segunda.
                writer.get(ThesisVersion, ids[0]).status = "draft"
                writer.delete(writer.get(ThesisVersion, ids[1]))
                writer.commit()
            return verify(source, timeout)

        core.verify_lean_source = during
        report = _run(db, core)
        assert [row["thesis_id"] for row in report["results"]] == ids
        assert report["stale_skipped"] == calls["verify"] == 2  # solo se compilan primera y tercera
        assert report["sealed"] == 1 and report["next_after_id"] == ids[-1]
        assert [event.resource_id for event in _audit(db, AUDIT_SEALED)] == [str(ids[-1])]


def _real_core_with_fake_compiler():
    """Núcleo real (formalización y cuadre) con compilador simulado que
    acepta: aquí se prueba la recuperación, no Lean, que ya compila el
    fichero v3 en test_thesis_lean con binario real cuando está."""
    from app.services import thesis_lean

    calls = {"verify": 0}

    def verify(source, timeout=None):
        calls["verify"] += 1
        return SimpleNamespace(
            compiled=True,
            sha256=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            error=None, lean_version="Lean (version 4.36.0)",
        )

    core = SimpleNamespace(
        from_thesis_version=thesis_lean.from_thesis_version,
        generate_lean_source=thesis_lean.generate_lean_source,
        verify_lean_source=verify,
        seal_payload=thesis_lean.seal_payload,
        bounded_timeout=thesis_lean.bounded_timeout,
        evidence_identity=thesis_lean.evidence_identity,
        expected_foots=thesis_lean.expected_foots,
    )
    return core, calls


def test_recupera_pesos_de_la_traza_y_reintenta_fallo_antiguo(db):
    """Mezcla histórica: pesos persistidos de otro modelo, esperado del
    motor. El fallo determinista registrado por el backfill anterior
    (sin backfill_version) no bloquea; con los pesos de la traza de la
    corrida que produjo los valores, sella en esquema 3 declarado."""
    from decimal import Decimal

    from app.services import thesis_lean

    thesis = _thesis(db, valuation_basis={"currency": "USD"})
    thesis.bear_value = Decimal("95.1682")
    thesis.base_value = Decimal("205.2477")
    thesis.bull_value = Decimal("385.1303")
    thesis.expected_value = Decimal("235.9206")
    thesis.current_price = Decimal("121.3200")
    thesis.scenario_probabilities = {
        "bear": 0.1428547029812883, "base": 0.635, "bull": 0.2221452970187117,
    }
    db.commit()
    db.refresh(thesis)

    engine_probs = {"bear": 0.13094939808, "base": 0.6184000000000001,
                    "bull": 0.25065060191999994}
    model = ValuationModel(
        company_id=thesis.company_id, model_type="standard_dcf", version=1,
        status="final", tenant_id=thesis.tenant_id,
        calculation_trace={
            "engine": "standard_dcf",
            "scenarios": {
                name: {"definition": {"probability": prob}}
                for name, prob in engine_probs.items()
            },
        },
    )
    db.add(model)
    db.flush()
    for scenario, value in (("bear", thesis.bear_value), ("base", thesis.base_value),
                            ("bull", thesis.bull_value)):
        db.add(ValuationOutput(
            valuation_model_id=model.id, scenario=scenario,
            value_per_share=value, output_payload={}, tenant_id=thesis.tenant_id,
        ))
    # Fallo de la pasada anterior, sin versión de procedimiento.
    persisted = thesis_lean.from_thesis_version(thesis, "NEM")
    db.add(AuditLog(
        action=AUDIT_NOT_SEALED, resource_type="thesis_version",
        resource_id=str(thesis.id), tenant_id=thesis.tenant_id,
        after_state={"evidence_identity": persisted.evidence_identity,
                     "reason": "decide proved the proposition false"},
    ))
    db.commit()

    core, calls = _real_core_with_fake_compiler()
    report = _run(db, core)
    assert report["sealed"] == 1, report
    assert report["sealed_with_recovered_probabilities"] == 1
    assert report["skipped_known_failure"] == 0
    assert calls["verify"] == 1
    db.refresh(thesis)
    seal = lean_seal_of(thesis)
    assert seal is not None and seal["proof_schema"] == 3
    assert seal["probability_source"] == "valuation_trace"
    assert seal["valuation_model_id"] == model.id
    rows = _audit(db, AUDIT_SEALED)
    assert rows[-1].after_state["probability_source"] == "valuation_trace"

    # Idempotente: la segunda pasada no recompila.
    report = _run(db, core)
    assert report["already_sealed"] == 1 and calls["verify"] == 1


def test_sin_corrida_que_cuadre_no_se_relaja(db):
    """Sin traza recuperable, la mezcla histórica sigue sin sello y el
    fallo queda registrado con la versión actual del procedimiento."""
    from decimal import Decimal

    thesis = _thesis(db, valuation_basis={"currency": "USD"})
    thesis.bear_value = Decimal("95.1682")
    thesis.base_value = Decimal("205.2477")
    thesis.bull_value = Decimal("385.1303")
    thesis.expected_value = Decimal("235.9206")
    thesis.current_price = Decimal("121.3200")
    thesis.scenario_probabilities = {
        "bear": 0.1428547029812883, "base": 0.635, "bull": 0.2221452970187117,
    }
    db.commit()

    core, calls = _core(outcomes={thesis.id: "decide"})
    # El doble no conoce expected_foots: se le da el real para que intente
    # recuperar y no encuentre corrida.
    from app.services import thesis_lean

    core.expected_foots = lambda inp: False
    core.from_thesis_version = thesis_lean.from_thesis_version
    core.generate_lean_source = lambda inp: f"{SOURCE}:{thesis.id}"
    report = _run(db, core)
    assert report["sealed"] == 0 and report["not_sealed_deterministic"] == 1
    assert calls["verify"] == 1
    rows = _audit(db, AUDIT_NOT_SEALED)
    assert rows[-1].after_state["backfill_version"] == 2
    db.refresh(thesis)
    assert lean_seal_of(thesis) is None
