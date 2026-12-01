"""scripts/bulk_approve_theses.py: dry-run por defecto, --confirm y --limit.

La aprobacion real (apply_approval_decision) se dobla: aqui se prueba lo que el
script decide (a quien aprueba y cuando), no la puerta de publicacion, que ya
tiene sus propios tests. El script filtra por tenant de forma explicita, asi
que el listener global se quita para probarlo.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "bulk_approve_theses.py"


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("bulk_approve_theses_under_test", SCRIPT)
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


@pytest.fixture
def world(script, monkeypatch, explicit_scope_only):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        t1, t2 = Tenant(external_id="t1", name="t1"), Tenant(external_id="t2", name="t2")
        setup.add_all([t1, t2])
        companies = {}
        for ticker in ("AAA", "BBB", "CCC", "DDD"):
            company = Company(
                ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD", sector="T",
                industry="T", company_type="stock", valuation_model="dcf",
                special_sources=[], special_risks=[], factor_tags=[],
            )
            setup.add(company)
            companies[ticker] = company
        setup.commit()
        tenants = (t1.id, t2.id)
        company_ids = {k: v.id for k, v in companies.items()}

    def add(tenant_id, ticker, version, status, margin=None):
        with Session(engine) as db:
            db.info["tenant_id"] = tenant_id
            db.add(ThesisVersion(
                company_id=company_ids[ticker], version=version, status=status,
                thesis_markdown="# t", executive_summary="s", margin_of_safety=margin,
            ))
            db.commit()

    calls: list[tuple[int, str, str]] = []

    def fake_apply(db, thesis_id, decision, *, via):
        thesis = db.get(ThesisVersion, thesis_id)
        ticker = db.get(Company, thesis.company_id).ticker
        if ticker == "CCC":
            raise ValueError("v1 is stale")
        calls.append((thesis_id, decision, via))

    monkeypatch.setattr(script, "apply_approval_decision", fake_apply)
    monkeypatch.setattr(script, "SessionLocal", lambda: Session(engine))
    return script, tenants, add, calls


def _run(script, capsys, monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["bulk_approve_theses.py", *args])
    script.main()
    return json.loads(capsys.readouterr().out)


def _seed(add, t1, t2):
    add(t1, "AAA", 1, "final")
    add(t1, "AAA", 2, "final")  # la mas reciente por empresa
    add(t1, "BBB", 1, "final")
    add(t1, "BBB", 2, "published")  # ya publicada: no necesita otra
    add(t1, "CCC", 1, "final")
    add(t1, "DDD", 1, "draft")  # no es final
    add(t2, "AAA", 7, "final")  # otro tenant: nunca


def test_dry_run_is_the_default_and_approves_nothing(world, capsys, monkeypatch):
    script, (t1, t2), add, calls = world
    _seed(add, t1, t2)
    out = _run(script, capsys, monkeypatch, "--tenant", str(t1))
    assert out["dry_run"] is True
    assert calls == [] and out["approved"] == [] and out["failed"] == []
    assert [(i["ticker"], i["version"]) for i in out["items"]] == [("AAA", 2), ("CCC", 1)]
    assert out["candidates"] == 2


def test_confirm_approves_candidates_with_the_ui_transition_and_reports_failures(world, capsys, monkeypatch):
    script, (t1, t2), add, calls = world
    _seed(add, t1, t2)
    out = _run(script, capsys, monkeypatch, "--tenant", str(t1), "--confirm")
    assert out["dry_run"] is False
    assert out["approved"] == ["AAA"]
    assert out["failed"] == [{"ticker": "CCC", "reason": "v1 is stale"}]
    assert [(decision, via) for _id, decision, via in calls] == [(script.DECISION_APPROVE, "bulk-cli")]


def test_limit_caps_how_many_companies_are_approved(world, capsys, monkeypatch):
    script, (t1, t2), add, calls = world
    _seed(add, t1, t2)
    out = _run(script, capsys, monkeypatch, "--tenant", str(t1), "--limit", "1", "--confirm")
    assert [i["ticker"] for i in out["items"]] == ["AAA"]
    assert out["approved"] == ["AAA"] and out["failed"] == [] and len(calls) == 1
    zero = _run(script, capsys, monkeypatch, "--tenant", str(t1), "--limit", "0", "--confirm")
    assert zero["items"] == [] and zero["approved"] == []
    assert len(calls) == 1


def test_other_tenant_candidates_are_never_listed(world, capsys, monkeypatch):
    script, (t1, t2), add, calls = world
    _seed(add, t1, t2)
    out = _run(script, capsys, monkeypatch, "--tenant", str(t2))
    assert [(i["ticker"], i["version"]) for i in out["items"]] == [("AAA", 7)]


def test_tickers_filter_and_margin_exclusion(world, capsys, monkeypatch):
    script, (t1, t2), add, calls = world
    add(t1, "AAA", 1, "final", margin=2.5)
    add(t1, "BBB", 1, "final", margin=0.3)
    add(t1, "CCC", 1, "final", margin=-1.0)  # justo en el limite: se queda
    only = _run(script, capsys, monkeypatch, "--tenant", str(t1), "--tickers", "bbb, ccc")
    assert [i["ticker"] for i in only["items"]] == ["BBB", "CCC"]
    capped = _run(script, capsys, monkeypatch, "--tenant", str(t1), "--max-abs-margin", "1.0")
    assert [i["ticker"] for i in capped["items"]] == ["BBB", "CCC"]  # |-1.0| no supera 1.0
    assert [e["ticker"] for e in capped["excluded"]] == ["AAA"]
    assert capped["excluded"][0]["margin_of_safety"] == 2.5
