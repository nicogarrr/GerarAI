"""build_many (lote de /research): lecturas acotadas.

Prod (3-dic-2026): GET /api/companies/snapshots tardaba 22-165 s con ~17 lotes
de 50 empresas concurrentes; thesis_versions/valuation_outputs pesan cientos de
MB/GB de JSON y texto. Antes `_published_theses_by_scope` traia TODAS las
versiones publicadas de TODOS los tenants con thesis_markdown completo y
`_engine_outputs_by_model` traia TODOS los outputs (payload completo) de cada
modelo, para quedarse con una fila por empresa/modelo.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Tenant, ThesisVersion, ValuationModel, ValuationOutput
from app.models.entities import Base
from app.services.company_snapshot_service import CompanySnapshotService

BIG = "X" * 5000


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        a, b = Tenant(external_id="ta", name="A"), Tenant(external_id="tb", name="B")
        setup.add_all([a, b])
        for t in ("AAA", "BBB"):
            setup.add(Company(
                ticker=t, name=t, exchange="NASDAQ", currency="USD", sector="T", industry="T",
                company_type="stock", valuation_model="dcf",
                special_sources=[], special_risks=[], factor_tags=[],
            ))
        setup.commit()
        ids = (a.id, b.id)
        cids = [c.id for c in setup.query(Company).order_by(Company.ticker)]
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda c, cur, st, p, ctx, m: statements.append(st))
    sessions: list[Session] = []

    def session_for(tenant_id: int) -> Session:
        s = Session(engine)
        s.info["tenant_id"] = tenant_id
        sessions.append(s)
        return s

    yield session_for, ids, cids, statements
    for s in sessions:
        s.close()
    engine.dispose()


def _thesis(db, tenant_id, company_id, version, status, summary):
    db.add(ThesisVersion(
        tenant_id=tenant_id, company_id=company_id, version=version, status=status,
        thesis_markdown=BIG, executive_summary=summary,
        narrative_sections=[{"t": BIG}],
    ))
    db.commit()


def test_published_by_scope_returns_one_latest_row_per_company_without_payloads(world):
    session_for, (a, b), (aaa, bbb), statements = world
    for v in (1, 2, 3):
        _thesis(session_for(a), a, aaa, v, "published", f"v{v}")
    _thesis(session_for(a), a, aaa, 4, "draft", "borrador")
    _thesis(session_for(a), a, bbb, 1, "published", "b1")
    db = session_for(b)
    statements.clear()
    shared, own = CompanySnapshotService._published_theses_by_scope(db, [aaa, bbb])
    assert len(statements) == 1
    text = " ".join(statements[0].split())
    # Select EXTERIOR (lo que el motor devuelve): sin los payloads grandes.
    # Postgres poda de la subconsulta con ventana las columnas no referenciadas.
    sel = text.split(" FROM (", 1)[0]
    assert "anon_1" in sel
    assert "thesis_markdown" not in sel and "narrative_sections" not in sel
    assert {k: v.executive_summary for k, v in shared.items()} == {aaa: "v3", bbb: "b1"}
    assert own == set()


def test_own_flag_comes_from_any_own_published_version_not_only_the_latest(world):
    session_for, (a, b), (aaa, bbb), _ = world
    _thesis(session_for(b), b, aaa, 1, "published", "propia vieja")
    _thesis(session_for(a), a, aaa, 5, "published", "de A nueva")
    shared, own = CompanySnapshotService._published_theses_by_scope(session_for(b), [aaa, bbb])
    assert shared[aaa].executive_summary == "de A nueva"
    assert own == {aaa}


def test_deferred_payload_is_not_readable_by_accident(world):
    session_for, (a, b), (aaa, _), _ = world
    _thesis(session_for(a), a, aaa, 1, "published", "v1")
    shared, _ = CompanySnapshotService._published_theses_by_scope(session_for(b), [aaa])
    with pytest.raises(Exception):  # raiseload: falla en vez de una query por empresa
        _ = shared[aaa].thesis_markdown


def _model(db, tenant_id, company_id):
    vm = ValuationModel(tenant_id=tenant_id, company_id=company_id, model_type="dcf", version=1, status="final")
    db.add(vm)
    db.flush()
    return vm


def _output(db, tenant_id, vm, scenario, payload, created_at=None):
    row = ValuationOutput(tenant_id=tenant_id, valuation_model_id=vm.id, scenario=scenario, output_payload=payload)
    if created_at is not None:
        row.created_at = created_at
    db.add(row)
    db.flush()
    return row


def test_engine_outputs_reads_payload_only_for_the_chosen_output(world):
    session_for, (a, _), (aaa, bbb), statements = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "bear", {"pick": "bear", "pad": BIG})
    _output(db, a, vm, "base", {"pick": "base", "pad": BIG})
    _output(db, a, vm, "bull", {"pick": "bull", "pad": BIG})
    db.commit()
    statements.clear()
    out = CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)])
    assert out[vm.id]["pick"] == "base"
    with_payload = [s for s in statements if "output_payload" in s]
    assert len(with_payload) == 1 and "valuation_outputs.id IN" in " ".join(with_payload[0].split())


def test_engine_outputs_falls_back_to_most_recent_when_no_base(world):
    session_for, (a, _), (aaa, _), _ = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "bear", {"pick": "bear"})
    _output(db, a, vm, "bull", {"pick": "bull"})
    db.commit()
    out = CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)])
    assert out[vm.id]["pick"] == "bull"  # mas reciente (created_at/id desc)


def test_engine_outputs_skips_base_with_non_dict_payload(world):
    session_for, (a, _), (aaa, _), _ = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "bear", {"pick": "bear"})
    _output(db, a, vm, "base", ["no", "dict"])
    db.commit()
    out = CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)])
    assert out[vm.id]["pick"] == "bear"


def test_engine_outputs_empty_when_no_payload_is_a_dict(world):
    session_for, (a, _), (aaa, _), _ = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "base", ["x"])
    db.commit()
    assert CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)]) == {}


def test_engine_outputs_shared_model_reads_other_tenant_outputs(world):
    session_for, (a, b), (aaa, _), _ = world
    da = session_for(a)
    vm = _model(da, a, aaa)
    _output(da, a, vm, "base", {"pick": "de A"})
    da.commit()
    out = CompanySnapshotService._engine_outputs_by_model(session_for(b), [(vm, True)])
    assert out[vm.id]["pick"] == "de A"


def test_engine_outputs_own_model_never_reads_other_tenant_outputs(world):
    session_for, (a, b), (aaa, _), _ = world
    da = session_for(a)
    vm = _model(da, a, aaa)
    _output(da, a, vm, "base", {"pick": "de A"})
    da.commit()
    # B pide el modelo de A como PROPIO: el filtro de tenant no debe devolver nada.
    assert CompanySnapshotService._engine_outputs_by_model(session_for(b), [(vm, False)]) == {}


T0 = datetime(2026, 1, 1, tzinfo=UTC)


def test_empty_dict_payload_is_a_valid_dict_and_wins_like_before(world):
    """Defecto de la auditoria: `next(...) or next(...)` trataba {} como ausente."""
    session_for, (a, _), (aaa, _), _ = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "base", {}, T0 + timedelta(hours=2))
    _output(db, a, vm, "bear", {"pick": "bear"}, T0 + timedelta(hours=1))
    db.commit()
    assert CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)]) == {vm.id: {}}


def test_empty_dict_found_in_the_fallback_branch_is_kept(world):
    session_for, (a, _), (aaa, _), _ = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "base", ["no dict"], T0 + timedelta(hours=3))   # elegido, no dict
    _output(db, a, vm, "base", {}, T0 + timedelta(hours=2))            # base con dict vacio
    _output(db, a, vm, "bull", {"pick": "bull"}, T0 + timedelta(hours=1))
    db.commit()
    assert CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)]) == {vm.id: {}}


def test_fallback_prefers_an_older_base_dict_over_a_newer_non_base_dict(world):
    session_for, (a, _), (aaa, _), _ = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "base", ["no dict"], T0 + timedelta(hours=3))
    _output(db, a, vm, "bull", {"pick": "bull nuevo"}, T0 + timedelta(hours=2))
    _output(db, a, vm, "base", {"pick": "base viejo"}, T0 + timedelta(hours=1))
    db.commit()
    assert CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)])[vm.id]["pick"] == "base viejo"


def test_ties_on_created_at_break_by_highest_id(world):
    session_for, (a, _), (aaa, bbb), _ = world
    db = session_for(a)
    vm = _model(db, a, aaa)
    _output(db, a, vm, "base", {"pick": "id bajo"}, T0)
    _output(db, a, vm, "base", {"pick": "id alto"}, T0)
    vm2 = _model(db, a, bbb)
    _output(db, a, vm2, "bear", {"pick": "id bajo"}, T0)
    _output(db, a, vm2, "bull", {"pick": "id alto"}, T0)
    db.commit()
    out = CompanySnapshotService._engine_outputs_by_model(db, [(vm, False), (vm2, False)])
    assert out[vm.id]["pick"] == "id alto"
    assert out[vm2.id]["pick"] == "id alto"


def test_latest_published_thesis_ties_on_version_break_by_newest_created_at(world):
    session_for, (a, b), (aaa, _), _ = world
    for tenant, hours, summary in ((a, 1, "mas vieja"), (b, 5, "mas nueva")):
        db = session_for(tenant)
        db.add(ThesisVersion(
            tenant_id=tenant, company_id=aaa, version=1, status="published", thesis_markdown="m",
            executive_summary=summary, created_at=T0 + timedelta(hours=hours),
        ))
        db.commit()
    shared, _ = CompanySnapshotService._published_theses_by_scope(session_for(a), [aaa])
    assert shared[aaa].executive_summary == "mas nueva"


def _reference_pick(items):
    """Semantica ANTERIOR (main): items = [(scenario, payload)] ya ordenados created/id desc."""
    chosen = next((p for sc, p in items if sc == "base" and isinstance(p, dict)), None)
    if chosen is None:
        chosen = next((p for _, p in items if isinstance(p, dict)), None)
    return chosen if isinstance(chosen, dict) else None


def test_differential_against_previous_semantics_on_random_datasets(world):
    session_for, (a, _), (aaa, _), _ = world
    rng = random.Random(6564)
    payloads = [{}, {"k": 1}, ["x"], {"pick": "p"}]
    for case in range(120):
        db = session_for(a)
        vm = _model(db, a, aaa)
        rows = []
        for n in range(rng.randint(1, 5)):
            scenario = rng.choice(["base", "bear", "bull"])
            payload = rng.choice(payloads)
            # created_at con empates a proposito: el id desc los desempata.
            created = T0 + timedelta(hours=rng.randint(0, 2))
            row = _output(db, a, vm, scenario, payload, created)
            rows.append((created, row.id, scenario, payload))
        db.commit()
        rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
        expected = _reference_pick([(sc, p) for _, _, sc, p in rows])
        got = CompanySnapshotService._engine_outputs_by_model(db, [(vm, False)]).get(vm.id)
        assert got == expected, (case, rows)
