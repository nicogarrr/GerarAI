"""Resumen de veredictos del Strategy Lab al RAG de conocimiento (PR-C).

Mismo patrón que PR-I (ProPicks): texto narrativo con fecha (N/D declarada
si el run no la tiene), veredicto con el MISMO mapa del cerebro, avisos del
motor verbatim, cifras ausentes = N/D, dedupe por contenido, RAG apagado =
no-op y hook que NUNCA rompe al llamador.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.entities import Base
from app.models.knowledge_rag import KnowledgeRagSource
from app.services import strategy_lab_rag_export as export_mod
from app.services.strategy_lab_rag_export import (
    export_hook,
    export_verdict_summary,
    render_verdict_summary,
)
from app.services.strategy_lab_verdicts import record_lab_verdict


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _verdict(db, **kwargs):
    result = {
        "veredicto": "dudoso",
        "estado": "calculado",
        "dsr": 0.42,
        "n_trials": 12,
        "avisos": ["umbrales sin calibrar", "no prueba que vaya a funcionar"],
    }
    result.update(kwargs.pop("result_over", {}))
    row, creada = record_lab_verdict(
        db,
        1,
        run_key=kwargs.pop("run_key", "run-2026-11"),
        strategy_key=kwargs.pop("strategy_key", "mi-estrategia"),
        result=result,
        as_of=kwargs.pop("as_of", datetime(2026, 11, 30, 9, 0, tzinfo=UTC)),
        **kwargs,
    )
    assert creada
    db.commit()
    return row


def _settings(tmp_path, enabled=True):
    return Settings(
        _env_file=None, knowledge_rag_min_free_gb=0,
        knowledge_rag_enabled=enabled,
        knowledge_rag_inbox_dir=tmp_path,
        knowledge_rag_max_file_mb=60,
    )


# --- render ----------------------------------------------------------------


def test_render_completo(db):
    v = _verdict(db)
    text = render_verdict_summary(v)
    assert "Veredicto del Strategy Lab: mi-estrategia (run run-2026-11)." in text
    assert "Fecha del run: 30/11/2026." in text
    assert "Veredicto guardado: dudoso, DSR 0,42, 12 pruebas." in text
    assert "- umbrales sin calibrar" in text  # avisos verbatim
    assert "- no prueba que vaya a funcionar" in text
    assert "constantes sin calibrar" in text  # caveat fijo


def test_render_determinista(db):
    v = _verdict(db)
    assert render_verdict_summary(v) == render_verdict_summary(v)


def test_render_sin_fecha_ni_dsr_nd(db):
    v = _verdict(db, as_of=None, result_over={"dsr": None, "n_trials": None})
    text = render_verdict_summary(v)
    assert "Fecha del run: N/D." in text
    assert "DSR N/D" in text
    assert "pruebas" not in text.split("DSR")[1].split("\n")[0]  # sin n_trials no se inventa
    assert "0,00" not in text  # nunca un 0 materializado


def test_render_estado_no_reconocido_crudo(db):
    v = _verdict(db, result_over={"veredicto": "valor_raro", "estado": "estado_raro"})
    text = render_verdict_summary(v)
    assert "estado no reconocido (estado_raro); no se traduce" in text
    assert "dudoso" not in text


# --- export ----------------------------------------------------------------


def test_export_disabled_no_hace_nada(db, tmp_path):
    v = _verdict(db)
    out = export_verdict_summary(db, v, settings=_settings(tmp_path, enabled=False))
    assert out == {"status": "disabled"}
    assert not list(tmp_path.rglob("*.txt"))
    assert db.query(KnowledgeRagSource).count() == 0


def test_export_registra_y_despacha(db, tmp_path):
    v = _verdict(db)
    sent = []
    out = export_verdict_summary(
        db,
        v,
        settings=_settings(tmp_path),
        dispatch=lambda sid, *, tenant_id: sent.append((sid, tenant_id)),
    )
    assert out["status"] == "queued" and out["dispatched"] is True
    assert sent == [(out["source_id"], 1)]
    source = db.get(KnowledgeRagSource, out["source_id"])
    assert source is not None
    fichero = tmp_path / source.filename
    assert fichero.is_file()
    assert render_verdict_summary(v) == fichero.read_text(encoding="utf-8")
    assert source.status == "queued"
    assert source.tenant_id == 1
    assert source.doc_type == "dataset" and source.corpus == "dated"
    assert source.rights == "private_use"
    assert source.as_of is not None
    assert source.source_uri == f"app://strategy-lab/verdicts/{v.id}"


def test_export_sin_fecha_usa_created_at(db, tmp_path):
    v = _verdict(db, as_of=None)
    out = export_verdict_summary(db, v, settings=_settings(tmp_path), dispatch=lambda sid, *, tenant_id: None)
    source = db.get(KnowledgeRagSource, out["source_id"])
    # as_of del documento = created_at de la fila (cuándo lo supimos), real.
    assert source.as_of == v.created_at.date()


def test_export_dedupe_no_duplica(db, tmp_path):
    v = _verdict(db)
    sent = []
    dispatch = lambda sid, *, tenant_id: sent.append(sid)  # noqa: E731
    first = export_verdict_summary(db, v, settings=_settings(tmp_path), dispatch=dispatch)
    second = export_verdict_summary(db, v, settings=_settings(tmp_path), dispatch=dispatch)
    assert second == {"status": "deduplicated", "source_id": first["source_id"]}
    assert len(sent) == 1
    assert db.query(KnowledgeRagSource).count() == 1


def test_export_despacho_roto_deja_queued(db, tmp_path):
    v = _verdict(db)

    def roto(sid, *, tenant_id):
        raise RuntimeError("cola caída")

    out = export_verdict_summary(db, v, settings=_settings(tmp_path), dispatch=roto)
    assert out["status"] == "queued" and out["dispatched"] is False
    assert db.get(KnowledgeRagSource, out["source_id"]).status == "queued"


def test_hook_nunca_rompe(db, monkeypatch):
    v = _verdict(db)
    monkeypatch.setattr(
        export_mod,
        "export_verdict_summary",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    export_hook(db, v)  # no lanza
