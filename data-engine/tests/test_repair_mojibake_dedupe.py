"""--dedupe-estimated de repair_mojibake: quita la copia SIN la clave
'estimated' solo cuando dos catalizadores del mismo (label, date) difieren
unicamente en esa clave; cualquier otro duplicado es conflicto reportado."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisVersion

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "repair_mojibake.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("repair_mojibake_dedupe_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 2
        yield session


def _models(mod):
    from app.models import entities

    return {name: getattr(entities, name) for name, _t, _j in mod.TARGETS}


PAIR_WITH = {"label": "Próximos resultados (estimado)", "date": "2027-02-03", "estimated": True}
PAIR_WITHOUT = {"label": "Próximos resultados (estimado)", "date": "2027-02-03"}


# --- unidad: dedupe_estimated_catalysts ------------------------------------


def test_pair_differing_only_in_the_key_keeps_the_copy_WITH_it(mod):
    out, conflicts = mod.dedupe_estimated_catalysts([PAIR_WITHOUT, dict(PAIR_WITH)])
    assert out == [PAIR_WITH]
    assert conflicts == []


def test_winner_keeps_its_position_and_surrounding_items(mod):
    other = {"label": "Dividendo", "date": "2027-01-15"}
    out, _ = mod.dedupe_estimated_catalysts([other, dict(PAIR_WITH), PAIR_WITHOUT])
    assert out == [other, PAIR_WITH]


def test_both_with_the_key_is_conflict_untouched(mod):
    a = {"label": "X", "date": "2027-01-01", "estimated": True}
    b = {"label": "X", "date": "2027-01-01", "estimated": False}
    out, conflicts = mod.dedupe_estimated_catalysts([a, b])
    assert out == [a, b]
    assert conflicts == [
        {
            "label": "X",
            "date": "2027-01-01",
            "items": 2,
            "with_estimated_key": 2,
            "identical_ignoring_estimated": True,
        }
    ]


def test_difference_in_another_field_is_conflict_untouched(mod):
    a = {"label": "X", "date": "2027-01-01", "source": "a"}
    b = {"label": "X", "date": "2027-01-01", "source": "b", "estimated": True}
    out, conflicts = mod.dedupe_estimated_catalysts([a, b])
    assert out == [a, b]
    assert conflicts[0]["identical_ignoring_estimated"] is False


def test_three_copies_is_conflict_untouched(mod):
    items = [dict(PAIR_WITHOUT), dict(PAIR_WITHOUT), dict(PAIR_WITH)]
    out, conflicts = mod.dedupe_estimated_catalysts(items)
    assert out == items
    assert conflicts[0]["items"] == 3


def test_same_label_different_date_is_not_a_group(mod):
    a = {"label": "X", "date": "2027-01-01"}
    b = {"label": "X", "date": "2027-02-01", "estimated": True}
    out, conflicts = mod.dedupe_estimated_catalysts([a, b])
    assert out == [a, b]
    assert conflicts == []


def test_non_list_and_clean_list_pass_through(mod):
    assert mod.dedupe_estimated_catalysts(None) == (None, [])
    assert mod.dedupe_estimated_catalysts("x") == ("x", [])
    assert mod.dedupe_estimated_catalysts([PAIR_WITH]) == ([PAIR_WITH], [])


# --- scan / apply / restore --------------------------------------------------


def _seed(db, catalysts, tenant=2, version=1, ticker="GOOGL"):
    company = Company(
        ticker=ticker,
        name="Alphabet",
        exchange="NASDAQ",
        currency="USD",
        company_type="operating",
        valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    version = ThesisVersion(
        tenant_id=tenant,
        company_id=company.id,
        version=version,
        status="published",
        thesis_markdown="Texto limpio",
        executive_summary="Limpio",
        rating="watch",
        catalysts=catalysts,
    )
    db.add(version)
    db.commit()
    return version


def test_scan_without_the_flag_plans_no_dedupe(mod, db):
    _seed(db, [dict(PAIR_WITH), dict(PAIR_WITHOUT)])
    plan = mod.scan(db, 2, _models(mod))
    assert plan["cells"] == []
    assert plan["estimated_conflicts"] == []


def test_scan_with_the_flag_plans_the_dedupe_and_reports_conflicts(mod, db):
    _seed(
        db,
        [
            dict(PAIR_WITH),
            dict(PAIR_WITHOUT),
            {"label": "C", "date": "2027-01-01", "estimated": True},
            {"label": "C", "date": "2027-01-01", "estimated": False},
        ],
    )
    plan = mod.scan(db, 2, _models(mod), dedupe_estimated=True)
    assert len(plan["cells"]) == 1
    cell = plan["cells"][0]
    assert cell["dedupe_estimated"] is True and cell["table"] == "thesis_versions"
    assert cell["new"] == [
        PAIR_WITH,
        {"label": "C", "date": "2027-01-01", "estimated": True},
        {"label": "C", "date": "2027-01-01", "estimated": False},
    ]
    assert len(plan["estimated_conflicts"]) == 1
    assert plan["estimated_conflicts"][0]["ticker"] == "GOOGL"


def test_apply_removes_the_loser_backup_first_and_restore_undoes(mod, db, tmp_path):
    version = _seed(db, [dict(PAIR_WITH), dict(PAIR_WITHOUT)])
    plan = mod.scan(db, 2, _models(mod), dedupe_estimated=True)
    backup = tmp_path / "backup.json"
    mod.apply_plan(db, plan, _models(mod), backup)
    saved = json.loads(backup.read_text(encoding="utf-8"))
    assert saved["cells"][0]["old"] == [PAIR_WITH, PAIR_WITHOUT]
    after = mod.scan(db, 2, _models(mod), dedupe_estimated=True)
    assert after["cells"] == []
    assert db.get(ThesisVersion, version.id).catalysts == [PAIR_WITH]
    mod.restore_backup(db, saved, _models(mod), 2)
    assert db.get(ThesisVersion, version.id).catalysts == [PAIR_WITH, PAIR_WITHOUT]


def test_other_tenant_is_never_touched(mod, db, tmp_path):
    own = _seed(db, [dict(PAIR_WITH), dict(PAIR_WITHOUT)])
    db.info["tenant_id"] = 3
    other = _seed(db, [dict(PAIR_WITH), dict(PAIR_WITHOUT)], tenant=3, version=2, ticker="MSFT")
    db.info["tenant_id"] = 2
    plan = mod.scan(db, 2, _models(mod), dedupe_estimated=True)
    mod.apply_plan(db, plan, _models(mod), tmp_path / "b.json")
    assert db.get(ThesisVersion, own.id).catalysts == [PAIR_WITH]
    assert db.get(ThesisVersion, other.id).catalysts == [PAIR_WITH, PAIR_WITHOUT]


def test_dedupe_combines_with_mojibake_repair_in_one_cell(mod, db):
    corrupt = {"label": "PrÃ³ximos resultados (estimado)", "date": "2027-02-03", "estimated": True}
    _seed(db, [corrupt, dict(PAIR_WITHOUT)])
    plan = mod.scan(db, 2, _models(mod), dedupe_estimated=True)
    assert len(plan["cells"]) == 1  # una sola celda: reparada y deduplicada
    assert plan["cells"][0]["new"] == [PAIR_WITH]
