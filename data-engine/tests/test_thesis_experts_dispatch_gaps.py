"""_run_thesis_experts: dispatch de etapas, consenso y _store_thesis_experts.

Todo el equipo de expertos y la historia de analistas se doblan: se prueba la
decision de thesis_service, no los colaboradores.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.services.analyst_history_service as analyst_history_mod
import app.services.expert_team.analyst_notes_source as notes_mod
import app.services.expert_team.recopilador as rec_mod
import app.services.expert_team.roster as roster_mod
import app.services.expert_team.service as service_mod
from app.models.entities import Base
from app.services import thesis_service as ts


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


class _StageResult:
    def __init__(self, data: dict, beliefs=None):
        self._data = data
        self.beliefs = beliefs

    def as_dict(self):
        return self._data


def _patch_common(monkeypatch, specs):
    monkeypatch.setattr(roster_mod, "pipeline_experts", lambda: specs)
    monkeypatch.setattr(service_mod, "run_context", lambda *a, **k: object())
    monkeypatch.setattr(notes_mod, "analyst_notes_source", lambda db: "nota")


def test_etapa_desconocida_rompe(db, monkeypatch):
    _patch_common(monkeypatch, [SimpleNamespace(name="desconocida", timeout_s=1)])
    with pytest.raises(ValueError, match="Etapa de tesis no soportada"):
        asyncio.run(ts._run_thesis_experts(db, "POOL", reasoner=object()))


def test_fallo_del_consenso_no_inventa_referencia(db, monkeypatch):
    _patch_common(monkeypatch, [SimpleNamespace(name="recopilador", timeout_s=1)])

    async def fake_recopilador(*a, **k):
        return _StageResult({"text": "inventario"})

    async def boom(symbol):
        raise RuntimeError("fuente caida")

    monkeypatch.setattr(rec_mod, "run_recopilador", fake_recopilador)
    monkeypatch.setattr(analyst_history_mod.analyst_history_service, "get", boom)
    out = asyncio.run(ts._run_thesis_experts(db, "POOL", reasoner=object()))
    assert out["consensus"] is None
    assert out["consensus_error"] == "RuntimeError"
    assert out["stages"] == [{"name": "recopilador", "text": "inventario"}]
    assert ts._SKEPTIC_LABELS not in out


def test_consenso_y_etiquetas_del_esceptico(db, monkeypatch):
    _patch_common(
        monkeypatch,
        [SimpleNamespace(name=n, timeout_s=1) for n in ("recopilador", "esceptico")],
    )

    async def fake_recopilador(*a, **k):
        return _StageResult({"text": "inventario"})

    async def fake_esceptico(*a, **k):
        return _StageResult({"text": "juicio"}, beliefs=["creencia"])

    async def history(symbol):
        return SimpleNamespace(consensus=SimpleNamespace(mean=7.5), source_url="https://fuente.test")

    import app.services.expert_team.esceptico as esceptico_mod

    monkeypatch.setattr(rec_mod, "run_recopilador", fake_recopilador)
    monkeypatch.setattr(esceptico_mod, "run_esceptico", fake_esceptico)
    monkeypatch.setattr(esceptico_mod, "labels_for_reconciliation", lambda beliefs: {"P": "alza"})
    monkeypatch.setattr(analyst_history_mod.analyst_history_service, "get", history)
    out = asyncio.run(ts._run_thesis_experts(db, "POOL", reasoner=object()))
    assert out["consensus"] == 7.5
    assert out["consensus_source"] == "https://fuente.test"
    assert out[ts._SKEPTIC_LABELS] == {"P": "alza"}
    assert [s["name"] for s in out["stages"]] == ["recopilador", "esceptico"]


# --- _store_thesis_experts ---------------------------------------------------

def test_store_sin_pipeline_no_escribe(db, monkeypatch):
    import app.services.expert_team.thesis_v2_experts as v2

    calls = []
    monkeypatch.setattr(v2, "store_pipeline", lambda *a: calls.append(a))
    ts._store_thesis_experts(db, SimpleNamespace(id=1), None)
    ts._store_thesis_experts(db, SimpleNamespace(id=1), {"stages": []})
    assert calls == []


def test_store_guarda_dentro_de_savepoint(db, monkeypatch):
    import app.services.expert_team.thesis_v2_experts as v2

    calls = []
    monkeypatch.setattr(v2, "store_pipeline", lambda *a: calls.append(a))
    pipeline = {"stages": [{"name": "recopilador"}]}
    ts._store_thesis_experts(db, SimpleNamespace(id=42), pipeline)
    assert len(calls) == 1
    assert calls[0][1] == 42
    assert calls[0][2] is pipeline


def test_store_un_fallo_no_rompe_la_tesis(db, monkeypatch):
    import app.services.expert_team.thesis_v2_experts as v2

    def boom(*a):
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(v2, "store_pipeline", boom)
    ts._store_thesis_experts(db, SimpleNamespace(id=1), {"stages": [{"name": "x"}]})


def test_mezcla_analistas_se_despacha_con_historia_y_notas(db, monkeypatch):
    _patch_common(monkeypatch, [SimpleNamespace(name="mezcla_analistas", timeout_s=1)])
    seen: dict = {}

    async def fake_blend(*a, **k):
        seen.update(k)
        return _StageResult({"text": "mezcla"})

    async def history(symbol):
        return SimpleNamespace(consensus=None, source_url=None)

    import app.services.expert_team.analyst_blend as blend_mod

    monkeypatch.setattr(blend_mod, "run_analyst_blend", fake_blend)
    monkeypatch.setattr(analyst_history_mod.analyst_history_service, "get", history)
    out = asyncio.run(ts._run_thesis_experts(db, "POOL", reasoner=object()))
    assert out["stages"] == [{"name": "mezcla_analistas", "text": "mezcla"}]
    assert callable(seen["load_history"])
    assert seen["extra_sources"] == ["nota"]
    assert out["consensus"] is None and out["consensus_source"] is None
    assert ts._SKEPTIC_LABELS not in out


def test_fallo_del_consenso_conserva_etiquetas_del_esceptico(db, monkeypatch):
    _patch_common(monkeypatch, [SimpleNamespace(name="esceptico", timeout_s=1)])

    async def fake_esceptico(*a, **k):
        return _StageResult({"text": "juicio"}, beliefs=["creencia"])

    async def boom(symbol):
        raise RuntimeError("fuente caida")

    import app.services.expert_team.esceptico as esceptico_mod

    monkeypatch.setattr(esceptico_mod, "run_esceptico", fake_esceptico)
    monkeypatch.setattr(esceptico_mod, "labels_for_reconciliation", lambda beliefs: {"P": "alza"})
    monkeypatch.setattr(analyst_history_mod.analyst_history_service, "get", boom)
    out = asyncio.run(ts._run_thesis_experts(db, "POOL", reasoner=object()))
    assert out["consensus"] is None
    assert out["consensus_error"] == "RuntimeError"
    assert out[ts._SKEPTIC_LABELS] == {"P": "alza"}


def test_store_un_fallo_no_deja_escrituras_parciales(db, monkeypatch):
    """El savepoint de verdad: si store_pipeline escribe algo y luego falla, esa escritura parcial
    NO queda en la transacción de la tesis. Sin ``begin_nested`` la fila parcial sobrevivía."""
    import app.services.expert_team.thesis_v2_experts as v2
    from app.models.entities import Company

    def escribe_y_rompe(session, company_id, pipeline):
        session.add(
            Company(ticker="PARCIAL", name="p", exchange="X", company_type="c", valuation_model="m")
        )
        session.flush()
        raise RuntimeError("tabla rota")

    monkeypatch.setattr(v2, "store_pipeline", escribe_y_rompe)
    ts._store_thesis_experts(db, SimpleNamespace(id=1), {"stages": [{"name": "x"}]})
    assert db.query(Company).filter_by(ticker="PARCIAL").count() == 0
    # Y la sesión de la tesis sigue usable después del fallo.
    db.add(Company(ticker="VIVA", name="v", exchange="X", company_type="c", valuation_model="m"))
    db.commit()
    assert db.query(Company).filter_by(ticker="VIVA").count() == 1
