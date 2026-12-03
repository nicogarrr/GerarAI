"""scripts/repair_mojibake.py: reparacion reversible por tramos, dedupe y backup."""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Base, Catalyst, Company, ThesisVersion

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "repair_mojibake.py"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("repair_mojibake_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _garble(text, codec="cp1252"):
    out = []
    for byte in text.encode("utf-8"):
        try:
            out.append(bytes([byte]).decode(codec))
        except UnicodeDecodeError:
            out.append(chr(byte))
    return "".join(out)


@pytest.mark.parametrize(
    "good",
    ["Próximos resultados", "¿Qué tal? España", "“cita” y café’s", "2° trimestre £5 ©", "Ñandú ñ ü É"],
)
def test_roundtrip_repairs_real_mojibake(mod, good):
    for codec in ("cp1252", "latin-1"):
        bad = _garble(good, codec)
        if bad == good:
            continue
        assert mod.has_mojibake(bad), (codec, bad)
        assert mod.repair_text(bad) == good, (codec, bad)


@pytest.mark.parametrize(
    "clean", ["Próximos resultados", "Ñandú", "Ã", "ÃÃ", "texto normal 100 %", "", "©", "Â"]
)
def test_clean_or_lone_markers_are_untouched(mod, clean):
    assert mod.repair_text(clean) == clean and not mod.has_mojibake(clean)


def test_mixed_field_repairs_only_the_corrupt_runs(mod):
    mixed = "PrÃ³ximos resultados y Próximos ya correctos, MÃ¡s"
    assert mod.repair_text(mixed) == "Próximos resultados y Próximos ya correctos, Más"


def test_repair_is_idempotent(mod):
    once = mod.repair_text("PrÃ³ximos EspaÃ±a")
    assert mod.repair_text(once) == once


def test_json_list_dedupes_identical_after_repair_keeping_order(mod):
    value = [
        {"label": "PrÃ³ximos resultados", "date": "2026-10-28"},
        {"label": "Otro", "date": "2026-11-01"},
        {"label": "Próximos resultados", "date": "2026-10-28"},
    ]
    new, count = mod.repair_json(value)
    assert count == 1
    assert new == [
        {"label": "Próximos resultados", "date": "2026-10-28"},
        {"label": "Otro", "date": "2026-11-01"},
    ]


def test_json_list_without_corruption_is_not_deduped(mod):
    value = [{"a": 1}, {"a": 1}]
    new, count = mod.repair_json(value)
    assert count == 0 and new == value


def test_json_keeps_numbers_and_nested(mod):
    new, count = mod.repair_json({"x": [1, 2.5, None, {"t": "EspaÃ±a"}], "n": 3})
    assert count == 1 and new == {"x": [1, 2.5, None, {"t": "España"}], "n": 3}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 2
        yield session


def _models(mod):
    from app.models import entities

    return {name: getattr(entities, name) for name, _t, _j in mod.TARGETS}


def _seed(db):
    company = Company(
        ticker="GOOGL",
        name="Alphabet",
        exchange="NASDAQ",
        currency="USD",
        company_type="operating",
        valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    db.add(
        ThesisVersion(
            tenant_id=2,
            company_id=company.id,
            version=1,
            status="published",
            thesis_markdown="Texto EspaÃ±a ok",
            executive_summary="Resumen limpio",
            rating="watch",
            catalysts=[
                {"label": "PrÃ³ximos resultados", "date": "2026-10-28"},
                {"label": "Próximos resultados", "date": "2026-10-28"},
            ],
        )
    )
    db.add_all(
        [
            Catalyst(
                tenant_id=2,
                company_id=company.id,
                title="PrÃ³ximos resultados",
                due_date=date(2026, 10, 28),
                catalyst_type="earnings",
            ),
            Catalyst(
                tenant_id=2,
                company_id=company.id,
                title="Próximos resultados",
                due_date=date(2026, 10, 28),
                catalyst_type="earnings",
            ),
            Catalyst(
                tenant_id=2,
                company_id=company.id,
                title="SoloMojibake Ã³",
                due_date=date(2026, 11, 1),
                catalyst_type="other",
            ),
        ]
    )
    db.commit()
    db.info["tenant_id"] = 3
    db.add(
        Catalyst(
            tenant_id=3, company_id=company.id, title="OtroTenant PrÃ³ximos", due_date=None, catalyst_type="x"
        )
    )
    db.commit()
    db.info["tenant_id"] = 2


def test_scan_reports_by_column_and_ticker_and_writes_nothing(mod, db):
    _seed(db)
    plan = mod.scan(db, 2, _models(mod))
    summary = mod.summarize(plan)
    assert summary["by_ticker"] == {"GOOGL": 4}
    assert summary["by_column"]["thesis_versions.catalysts"] == 1
    assert summary["by_column"]["thesis_versions.thesis_markdown"] == 1
    assert summary["by_column"]["catalysts.title"] == 2
    assert summary["catalyst_rows_to_delete_as_duplicates"] == 1
    assert db.scalar(select(Catalyst.title).where(Catalyst.title.like("PrÃ%"), Catalyst.tenant_id == 2))


def test_apply_writes_backup_first_repairs_dedupes_and_leaves_other_tenant(mod, db, tmp_path):
    _seed(db)
    models = _models(mod)
    backup = tmp_path / "b.json"
    plan = mod.scan(db, 2, models)
    mod.apply_plan(db, plan, models, backup)
    saved = json.loads(backup.read_text(encoding="utf-8"))
    assert any(c["old"] == "PrÃ³ximos resultados" for c in saved["cells"])
    assert (
        len(saved["deleted_rows"]) == 1 and saved["deleted_rows"][0]["row"]["title"] == "PrÃ³ximos resultados"
    )
    titles = sorted(db.scalars(select(Catalyst.title).where(Catalyst.tenant_id == 2)).all())
    assert titles == ["Próximos resultados", "SoloMojibake ó"]
    thesis = db.scalar(select(ThesisVersion))
    assert thesis.catalysts == [{"label": "Próximos resultados", "date": "2026-10-28"}]
    assert thesis.thesis_markdown == "Texto España ok"
    other = db.scalar(
        select(Catalyst.title).where(Catalyst.tenant_id == 3).execution_options(include_all_tenants=True)
    )
    assert other == "OtroTenant PrÃ³ximos"
    assert mod.scan(db, 2, models)["cells"] == []


def test_backup_failure_touches_nothing(mod, db, tmp_path):
    _seed(db)
    models = _models(mod)
    plan = mod.scan(db, 2, models)
    with pytest.raises(OSError):
        mod.apply_plan(db, plan, models, tmp_path / "no_dir" / "b.json")
    assert db.scalar(select(Catalyst.title).where(Catalyst.title.like("PrÃ%"), Catalyst.tenant_id == 2))
    assert db.scalar(select(ThesisVersion.thesis_markdown)) == "Texto EspaÃ±a ok"


def test_main_dry_run_and_apply_requires_backup(mod, monkeypatch):
    monkeypatch.setattr("sys.argv", ["x", "--tenant", "2", "--apply"])
    with pytest.raises(SystemExit) as exc:
        mod.main()
    assert exc.value.code == 2


def test_scan_never_includes_other_tenants_even_without_session_filter(mod, db):
    _seed(db)
    db.info.pop("tenant_id")  # sin filtro de sesion: solo el filtro explicito protege
    plan = mod.scan(db, 2, _models(mod))
    titles = [c["old"] for c in plan["cells"] if c["table"] == "catalysts"]
    assert "OtroTenant PrÃ³ximos" not in titles and len(titles) == 2
    assert mod.summarize(plan)["catalyst_rows_to_delete_as_duplicates"] == 1


def test_two_corrupt_duplicates_without_a_clean_one_keep_exactly_one(mod, db):
    company = Company(
        ticker="X",
        name="X",
        exchange="NYSE",
        currency="USD",
        company_type="operating",
        valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    for title in ("PrÃ³ximos", "PrÃ³ximos"):
        db.add(Catalyst(tenant_id=2, company_id=company.id, title=title, due_date=None, catalyst_type="e"))
    db.commit()
    plan = mod.scan(db, 2, _models(mod))
    assert len(plan["deletions"]) == 1 and len(plan["cells"]) == 2


def test_failure_midway_rolls_back_everything(mod, db, tmp_path):
    _seed(db)
    models = _models(mod)
    plan = mod.scan(db, 2, models)
    plan["cells"].append({"table": "no_such_table", "pk": 1, "column": "x", "old": "a", "new": "b"})
    with pytest.raises(KeyError):
        mod.apply_plan(db, plan, models, tmp_path / "b.json")
    assert db.scalar(select(ThesisVersion.thesis_markdown)) == "Texto EspaÃ±a ok"
    assert db.scalar(select(Catalyst.title).where(Catalyst.title.like("PrÃ%"), Catalyst.tenant_id == 2))
