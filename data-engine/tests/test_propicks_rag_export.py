"""Resumen de runs ProPicks al RAG de conocimiento (PR-I).

Texto narrativo con fecha, cifras solo de las filas guardadas, dedupe por
contenido, RAG desactivado = no-op, y el hook de cierre NUNCA rompe el
funnel. El índice vectorial no se toca: solo se entrega un .txt al inbox y
se registra con el pipeline existente.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import Company
from app.models.entities import Base, ProPickCandidate, ProPickRun
from app.models.knowledge_rag import KnowledgeRagSource
from app.services import propicks_funnel_service as funnel
from app.services import propicks_rag_export as export_mod
from app.services.propicks_rag_export import export_hook, export_run_summary, render_run_summary


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(
            Company(
                ticker="ASTS",
                name="AST SpaceMobile",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.add(
            Company(
                ticker="MSFT",
                name="Microsoft",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


def _settings(tmp_path, enabled=True):
    return Settings(
        _env_file=None, knowledge_rag_min_free_gb=0,
        knowledge_rag_enabled=enabled,
        knowledge_rag_inbox_dir=tmp_path,
        knowledge_rag_max_file_mb=60,
    )


def _run(db):
    row = ProPickRun(
        tenant_id=1,
        as_of=datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
        status="completed",
        funnel_version="propicks-funnel-v1",
        universe_size=100,
        passed_count=2,
        top_n=20,
        params={},
    )
    db.add(row)
    db.commit()
    return row


def _cand(db, run, ticker, rank, score=87.3, passed=True):
    company = db.query(Company).filter(Company.ticker == ticker).one()
    row = ProPickCandidate(
        tenant_id=1,
        run_id=run.id,
        company_id=company.id,
        passed=passed,
        rank=rank,
        score=score,
        failed_gates=[],
        metrics={},
        coverage={},
    )
    db.add(row)
    db.commit()
    return row


# --- render ----------------------------------------------------------------


def test_render_con_fecha_y_picks(db):
    run = _run(db)
    _cand(db, run, "MSFT", 2, 80.1)
    _cand(db, run, "ASTS", 1, 87.3)
    text = render_run_summary(db, run)
    assert "Resumen del run ProPicks del 01/12/2026" in text
    assert f"run #{run.id}" in text
    assert "propicks-funnel-v1" in text
    assert "100 valores" in text and "2 pasan" in text
    # Orden por puesto y score con decimal de casa.
    assert text.index("1. ASTS (AST SpaceMobile) - score 87,3.") < text.index(
        "2. MSFT (Microsoft) - score 80,1."
    )
    assert "No es una recomendación de compra" in text


def test_render_determinista(db):
    run = _run(db)
    _cand(db, run, "ASTS", 1)
    assert render_run_summary(db, run) == render_run_summary(db, run)


def test_render_fallado_con_score_no_aparece(db):
    # Defensa: aunque una fila fallada trajera score, no es un pick.
    run = _run(db)
    _cand(db, run, "ASTS", None, score=99.9, passed=False)
    _cand(db, run, "MSFT", 1, score=80.1)
    text = render_run_summary(db, run)
    assert "ASTS" not in text
    assert "1. MSFT" in text


def test_render_pasado_sin_score_no_rompe(db):
    # El funnel puede cerrar un candidato con score None (pesos vacíos):
    # no es un pick y no rompe el resumen.
    run = _run(db)
    _cand(db, run, "ASTS", None, score=None, passed=True)
    text = render_run_summary(db, run)
    assert "ASTS" not in text
    assert "Ningún valor pasó todos los filtros" in text


def test_render_sin_ganadores(db):
    run = _run(db)
    _cand(db, run, "ASTS", None, score=None, passed=False)
    text = render_run_summary(db, run)
    assert "Ningún valor pasó todos los filtros" in text
    assert "ASTS" not in text  # un candidato fallado no aparece como pick


# --- export ----------------------------------------------------------------


def test_export_disabled_no_hace_nada(db, tmp_path):
    run = _run(db)
    _cand(db, run, "ASTS", 1)
    out = export_run_summary(db, run, settings=_settings(tmp_path, enabled=False))
    assert out == {"status": "disabled"}
    assert not list(tmp_path.rglob("*.txt"))
    assert db.query(KnowledgeRagSource).count() == 0


def test_export_registra_y_despacha(db, tmp_path):
    run = _run(db)
    _cand(db, run, "ASTS", 1)
    sent = []
    out = export_run_summary(
        db,
        run,
        settings=_settings(tmp_path),
        dispatch=lambda sid, *, tenant_id: sent.append((sid, tenant_id)),
    )
    assert out["status"] == "queued" and out["dispatched"] is True
    assert sent == [(out["source_id"], 1)]
    source = db.get(KnowledgeRagSource, out["source_id"])
    assert source is not None
    fichero = tmp_path / source.filename
    assert fichero.is_file()
    assert render_run_summary(db, run) == fichero.read_text(encoding="utf-8")
    assert source.status == "queued"
    assert source.tenant_id == 1
    assert source.doc_type == "dataset"
    assert source.corpus == "dated"
    assert source.rights == "private_use"
    assert source.as_of is not None  # corpus dated exige fecha
    assert source.language == "es"
    assert source.source_uri == f"app://propicks/runs/{run.id}"


def test_export_dedupe_no_duplica(db, tmp_path):
    run = _run(db)
    _cand(db, run, "ASTS", 1)
    sent = []
    dispatch = lambda sid, *, tenant_id: sent.append(sid)  # noqa: E731
    first = export_run_summary(db, run, settings=_settings(tmp_path), dispatch=dispatch)
    second = export_run_summary(db, run, settings=_settings(tmp_path), dispatch=dispatch)
    assert second == {"status": "deduplicated", "source_id": first["source_id"]}
    assert len(sent) == 1  # el duplicado no se redespacha
    assert db.query(KnowledgeRagSource).count() == 1


def test_export_despacho_roto_deja_queued(db, tmp_path):
    run = _run(db)
    _cand(db, run, "ASTS", 1)

    def roto(sid, *, tenant_id):
        raise RuntimeError("cola caída")

    out = export_run_summary(db, run, settings=_settings(tmp_path), dispatch=roto)
    assert out["status"] == "queued" and out["dispatched"] is False
    source = db.get(KnowledgeRagSource, out["source_id"])
    assert source.status == "queued"  # reencolable, no failed


# --- hook de cierre --------------------------------------------------------


def test_hook_nunca_rompe(db, monkeypatch):
    run = _run(db)
    monkeypatch.setattr(
        export_mod,
        "export_run_summary",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    export_hook(db, run)  # no lanza


def _mini_funnel(db):
    company = db.query(Company).filter(Company.ticker == "ASTS").one()
    result = funnel.FunnelResult(
        company_id=company.id,
        passed=True,
        score=90.0,
        failed_gates=[],
        metrics={},
        coverage={},
    )
    stats = {
        "version": "propicks-funnel-v1",
        "universe_size": 1,
        "passed_count": 1,
        "duration_ms": 5,
        "params": {},
    }
    return [result], stats


def test_execute_run_llama_al_hook(db, monkeypatch, tmp_path):
    monkeypatch.setattr(funnel, "run_funnel", lambda db_, *, top_n=20: _mini_funnel(db))
    llamadas = []
    monkeypatch.setattr(
        export_mod,
        "export_run_summary",
        lambda db_, run, **k: llamadas.append(run.id) or {"status": "disabled"},
    )
    run = funnel.execute_run(db)
    assert llamadas == [run.id]
    assert db.query(ProPickRun).count() == 1


def test_execute_run_sobrevive_a_un_export_roto(db, monkeypatch):
    monkeypatch.setattr(funnel, "run_funnel", lambda db_, *, top_n=20: _mini_funnel(db))
    monkeypatch.setattr(
        export_mod,
        "export_run_summary",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disco lleno")),
    )
    run = funnel.execute_run(db)  # el run se completa igualmente
    assert run.id is not None
    assert db.query(ProPickCandidate).count() == 1
