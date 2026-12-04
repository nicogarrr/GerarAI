"""scripts/backfill_document_accession.py: accession desde la URL EDGAR, sin red.

Se prueba el parseo estricto, que solo se rellena accession_number (nunca
form), que no se pisa nada, el aislamiento por tenant, el dry-run, el backup y
la restauracion.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, Document
from app.models.entities import Base

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "backfill_document_accession.py"
NVDA_URL = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("backfill_document_accession_under_test", SCRIPT)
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


def _company(ticker: str, cik: str | None) -> Company:
    return Company(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="USD",
        sector="T",
        industry="T",
        company_type="stock",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
        cik=cik,
    )


@pytest.fixture
def world(script, explicit_scope_only):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        setup.add_all([_company("NVDA", "0001045810"), _company("AAPL", None)])
        setup.flush()
        nvda, aapl = setup.query(Company).order_by(Company.id).all()
        rows = [
            # 1: candidato (tenant 2)
            dict(
                company_id=nvda.id,
                tenant_id=2,
                source_type="SEC",
                source_url=NVDA_URL,
                metadata_={"parser": "x"},
            ),
            # 2: mismo documento en otro tenant: no se toca con --tenant-id 2
            dict(company_id=nvda.id, tenant_id=3, source_type="SEC", source_url=NVDA_URL, metadata_={}),
            # 3: ya tiene accession distinta: no se pisa
            dict(
                company_id=nvda.id,
                tenant_id=2,
                source_type="SEC",
                source_url=NVDA_URL,
                metadata_={"accession_number": "0000000000-00-000000", "form": "10-K"},
            ),
            # 4: no SEC
            dict(company_id=nvda.id, tenant_id=2, source_type="IR", source_url=NVDA_URL, metadata_={}),
            # 5: URL no EDGAR inequivoca
            dict(
                company_id=nvda.id,
                tenant_id=2,
                source_type="SEC",
                source_url="https://example.com/Archives/edgar/data/1045810/000104581026000021/a.htm",
                metadata_={},
            ),
            # 6: CIK de la URL distinto al de la empresa
            dict(
                company_id=nvda.id,
                tenant_id=2,
                source_type="SEC",
                source_url="https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl.htm",
                metadata_={},
            ),
            # 7: empresa sin CIK: se acepta por la URL
            dict(
                company_id=aapl.id,
                tenant_id=2,
                source_type="SEC",
                source_url="https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl.htm",
                metadata_={},
            ),
        ]
        for row in rows:
            setup.add(Document(title="t", **row))
        setup.commit()
    yield script, engine
    engine.dispose()


def _meta(engine, doc_id: int) -> dict:
    with Session(engine) as db:
        return dict(db.get(Document, doc_id).metadata_ or {})


def test_accession_from_url_is_strict(script):
    assert script.accession_from_url(NVDA_URL) == ("1045810", "0001045810-26-000021")
    assert script.accession_from_url(
        "https://sec.gov/Archives/edgar/data/0000320193/000032019325000079/x.htm"
    ) == (
        "320193",
        "0000320193-25-000079",
    )
    for bad in (
        None,
        "",
        "http://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/a.htm",
        "https://www.sec.gov/Archives/edgar/data/1045810/00010458102600002/a.htm",
        "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/",
        "https://evil.sec.gov.example/Archives/edgar/data/1045810/000104581026000021/a.htm",
    ):
        assert script.accession_from_url(bad) is None


def test_selects_only_tenant_sec_rows_missing_accession(world):
    script, engine = world
    with Session(engine) as db:
        candidates, skipped = script.select_candidates(db, 2)
    assert [c["document_id"] for c in candidates] == [1, 7]
    assert {c["document_id"]: c["accession_number"] for c in candidates} == {
        1: "0001045810-26-000021",
        7: "0000320193-25-000079",
    }
    assert sorted((s["document_id"], s["reason"]) for s in skipped) == [
        (5, "URL no es un documento EDGAR inequivoco"),
        (6, "CIK de la URL distinto al de la empresa"),
    ]


def test_apply_fills_only_accession_and_never_form(world):
    script, engine = world
    with Session(engine) as db:
        candidates, _ = script.select_candidates(db, 2)
        assert script.apply_candidates(db, candidates) == 2
    assert _meta(engine, 1) == {"parser": "x", "accession_number": "0001045810-26-000021"}
    assert "form" not in _meta(engine, 1)
    assert "form" not in _meta(engine, 7)
    # otro tenant, ya informado, no SEC, URL ajena y CIK distinto: intactos
    assert _meta(engine, 2) == {}
    assert _meta(engine, 3) == {"accession_number": "0000000000-00-000000", "form": "10-K"}
    assert _meta(engine, 4) == {}
    assert _meta(engine, 5) == {}
    assert _meta(engine, 6) == {}


def test_apply_does_not_overwrite_a_value_that_appeared_after_selection(world):
    script, engine = world
    with Session(engine) as db:
        candidates, _ = script.select_candidates(db, 2)
    with Session(engine) as db:
        db.get(Document, 1).metadata_ = {"accession_number": "9999999999-99-999999"}
        db.commit()
    with Session(engine) as db:
        assert script.apply_candidates(db, candidates) == 1
    assert _meta(engine, 1) == {"accession_number": "9999999999-99-999999"}


def test_apply_ignores_candidate_from_another_tenant(world):
    script, engine = world
    with Session(engine) as db:
        forged = [
            {
                "document_id": 2,
                "tenant_id": 2,
                "accession_number": "0001045810-26-000021",
                "previous_metadata": {},
            }
        ]
        assert script.apply_candidates(db, forged) == 0
    assert _meta(engine, 2) == {}


def test_selection_does_not_write(world):
    script, engine = world
    with Session(engine) as db:
        script.select_candidates(db, 2)
    assert _meta(engine, 1) == {"parser": "x"}


def test_restore_returns_previous_metadata_only_where_untouched_since(world):
    script, engine = world
    with Session(engine) as db:
        candidates, _ = script.select_candidates(db, 2)
        script.apply_candidates(db, candidates)
    # La fila 7 se corrige a mano despues del backfill: la restauracion no la toca.
    with Session(engine) as db:
        db.get(Document, 7).metadata_ = {"accession_number": "1111111111-11-111111", "form": "10-K"}
        db.commit()
    backup = json.loads(json.dumps({"items": candidates}))["items"]
    with Session(engine) as db:
        assert script.restore_backup(db, 2, backup) == 1
    assert _meta(engine, 1) == {"parser": "x"}
    assert _meta(engine, 7) == {"accession_number": "1111111111-11-111111", "form": "10-K"}


def test_restore_is_tenant_scoped(world):
    script, engine = world
    item = {"document_id": 2, "tenant_id": 3, "accession_number": "x", "previous_metadata": {"a": 1}}
    with Session(engine) as db:
        db.get(Document, 2).metadata_ = {"accession_number": "x"}
        db.commit()
    with Session(engine) as db:
        assert script.restore_backup(db, 2, [item]) == 0
    assert _meta(engine, 2) == {"accession_number": "x"}


def _run_main(script, engine, monkeypatch, capsys, *argv):
    monkeypatch.setattr(script, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr("sys.argv", ["backfill_document_accession.py", *argv])
    script.main()
    return json.loads(capsys.readouterr().out)


def test_main_dry_run_by_default_and_confirm_requires_backup(world, monkeypatch, capsys):
    script, engine = world
    out = _run_main(script, engine, monkeypatch, capsys, "--tenant-id", "2")
    assert out["dry_run"] is True
    assert out["candidates"] == 2
    assert out["filled"] == 0
    assert _meta(engine, 1) == {"parser": "x"}
    monkeypatch.setattr("sys.argv", ["backfill_document_accession.py", "--tenant-id", "2", "--confirm"])
    with pytest.raises(SystemExit):
        script.main()
    assert _meta(engine, 1) == {"parser": "x"}


def test_main_confirm_writes_backup_then_restore_roundtrip(world, monkeypatch, capsys, tmp_path):
    script, engine = world
    backup = tmp_path / "acc.json"
    out = _run_main(
        script, engine, monkeypatch, capsys, "--tenant-id", "2", "--confirm", "--backup", str(backup)
    )
    assert out["filled"] == 2
    saved = json.loads(backup.read_text(encoding="utf-8"))
    assert saved["tenant_id"] == 2
    assert [i["document_id"] for i in saved["items"]] == [1, 7]
    assert saved["items"][0]["previous_metadata"] == {"parser": "x"}
    assert _meta(engine, 1)["accession_number"] == "0001045810-26-000021"
    out = _run_main(script, engine, monkeypatch, capsys, "--tenant-id", "2", "--restore", str(backup))
    assert out == {"restored": 2}
    assert _meta(engine, 1) == {"parser": "x"}
    assert _meta(engine, 7) == {}


def test_main_confirm_refuses_to_overwrite_existing_backup(world, monkeypatch, capsys, tmp_path):
    script, engine = world
    backup = tmp_path / "acc.json"
    backup.write_text("previo", encoding="utf-8")
    monkeypatch.setattr(script, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr("sys.argv", ["x.py", "--tenant-id", "2", "--confirm", "--backup", str(backup)])
    with pytest.raises(SystemExit):
        script.main()
    assert backup.read_text(encoding="utf-8") == "previo"
    assert _meta(engine, 1) == {"parser": "x"}


def test_second_confirm_with_same_backup_keeps_first_restore_point(world, monkeypatch, capsys, tmp_path):
    script, engine = world
    backup = tmp_path / "acc.json"
    _run_main(script, engine, monkeypatch, capsys, "--tenant-id", "2", "--confirm", "--backup", str(backup))
    first = backup.read_text(encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["x.py", "--tenant-id", "2", "--confirm", "--backup", str(backup)])
    with pytest.raises(SystemExit):
        script.main()
    assert backup.read_text(encoding="utf-8") == first


def test_limit_caps_candidates_and_zero_selects_none(world):
    script, engine = world
    with Session(engine) as db:
        one, _ = script.select_candidates(db, 2, limit=1)
        none, _ = script.select_candidates(db, 2, limit=0)
        every, _ = script.select_candidates(db, 2, limit=None)
    assert [c["document_id"] for c in one] == [1]
    assert none == []
    assert len(every) == 2


def test_main_limit_flag_reaches_selection(world, monkeypatch, capsys):
    script, engine = world
    out = _run_main(script, engine, monkeypatch, capsys, "--tenant-id", "2", "--limit", "1")
    assert out["candidates"] == 1
