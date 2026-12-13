"""Una tesis conserva su reparto, cifras y fuentes al volver a abrir el informe."""

from __future__ import annotations

import json
from copy import deepcopy

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.thesis_v2 import get_thesis_v2
from app.models import Company, Tenant
from app.models.entities import Base, Document, DocumentChunk
from app.services import shareholder_irr_service as irr
from app.services.expert_team import sotp_valuer
from app.services.expert_team import thesis_v2 as thesis
from app.valuation import shareholder_irr as engine
from app.valuation import shareholder_irr_rules as rules
from tests.test_thesis_v2 import _reply


@pytest.fixture
def store(monkeypatch):
    """SQL, servicios y cálculo reales. Solo son ficticios los datos de entrada y el redactor."""
    sp = engine.StartingPoint(
        price=60, shares_diluted=180, revenue=6400, ebitda=1450, debt=3000, currency="EUR"
    )
    hist = rules.History(
        years=[2021, 2022, 2023, 2024], revenue=[5000, 5600, 6000, 6400],
        earnings=[1100, 1250, 1300, 1450], operating_cash_flow=[900, 1000, 1050, 1200],
        capex=[-300, -320, -330, -350], dividends=[-100, -110, -120, -130],
        buybacks=[0, -200, -100, -150], acquisitions=[-200, -250, -150, -300],
    )
    cites = {
        "annual": {"revenue": {str(y): {"value": v} for y, v in zip(hist.years, hist.revenue, strict=True)}},
        "price": {"document": "Cierre"},
        "method": {"chosen": "tir_ev_ebitda", "discarded": {"sotp": "sin desglose"}},
    }
    peers = [{"ticker": f"P{i}", "name": f"Peer {i}", "multiple": x} for i, x in enumerate([12, 14, 16])]
    monkeypatch.setattr(irr, "starting_point", lambda *a, **k: (sp, hist, [], deepcopy(cites)))
    monkeypatch.setattr(irr, "_peer_multiples", lambda *a, **k: peers)
    monkeypatch.setattr(irr, "guidance_growth", lambda *a, **k: (None, None))
    monkeypatch.setattr(sotp_valuer, "_capm_cost_of_equity", lambda *a, **k: (0.09, "synthetic"))
    sql = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(sql)
    with Session(sql) as db:
        db.add(Tenant(id=1, external_id="fixture-tenant", name="Test"))
        db.flush()
        db.info["tenant_id"] = 1
        company = Company(
            ticker="TEST", name="Test SA", exchange="NYSE", currency="EUR", sector="Tech",
            industry="Software", company_type="operating", valuation_model="unassigned",
            factor_tags=[], special_sources=[], special_risks=[],
        )
        db.add(company)
        db.flush()
        doc = Document(
            company_id=company.id, title="Informe A", source_type="sec_filing",
            source_url="https://example.invalid/a",
        )
        db.add(doc)
        db.flush()
        db.add(DocumentChunk(
            document_id=doc.id, chunk_index=0,
            text="The business segment has costs and customers. The company has a brand, competitive risks "
                 "and a network effect. The chief executive gave guidance and an outlook. Its product strategy "
                 "targets a different customer base.",
        ))
        db.commit()
        yield db, company, doc
    sql.dispose()


def _generate(db, company, choice="sesgo_bajista"):
    async def answer(system, user, max_tokens, task):
        result = json.loads(await _reply(None, False)(system, user, max_tokens, task))
        result["probabilidades"] = choice
        return json.dumps(result)

    return thesis.generate_thesis_v2(db, company, reasoner=answer)


@pytest.mark.parametrize("choice", rules.PROBABILITY_SETS)
def test_reabrir_respeta_tir_valor_probabilidades_y_fuentes(store, choice):
    db, company, _ = store
    original = _generate(db, company, choice)
    assert original["status"] == "ok" and original["probability_choice"] == choice
    assert original["sources"] == ["Informe A"]
    read = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert read["stale"] is False
    assert read["headline"] == original["headline"]
    assert read["sections"] == original["sections"]
    assert read["sources"] == original["sources"]
    assert read["probability_choice"] == choice


def test_correccion_de_fuente_no_reatribuye_texto_guardado(store):
    db, company, doc = store
    original = _generate(db, company)
    # El texto del pasaje y todos los datos financieros siguen idénticos.
    doc.title, doc.source_url = "Informe B", "https://example.invalid/b"
    db.commit()
    read = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert read["sources"] == ["Informe A"]
    assert read["stale"] is True
    assert read["headline"] == original["headline"]
    assert read["sections"] == original["sections"]
    regen = _generate(db, company)
    assert regen["fingerprint"] != original["fingerprint"]
    assert regen["sources"] == ["Informe B"]
    assert get_thesis_v2(company.ticker, db=db)["thesis"]["stale"] is False


@pytest.mark.parametrize("keep_tables", [False, True])
def test_version_anterior_sin_inventario_de_fuentes(store, keep_tables):
    db, company, _ = store
    original = _generate(db, company)
    row = thesis._latest_row(db, company)
    meta = dict(row.metadata_)
    for key in ("sources", "section_layout"):
        meta.pop(key, None)
    if not keep_tables:
        meta.pop("tables")
    row.metadata_ = meta
    db.commit()
    read = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert read["stale"] is False
    assert read["sources"] == []
    assert any("fuentes" in msg for msg in read["warnings"])
    assert read["headline"] == original["headline"]
    assert read["sections"] == original["sections"]

def test_cache_sin_llm_y_cambio_de_tasa_no_reescriben_el_informe(store, monkeypatch):
    db, company, _ = store
    original = _generate(db, company)
    cached = _generate(db, company)
    assert cached["status"] == "cached" and cached["llm_calls"] == 0
    assert cached["headline"] == original["headline"]
    assert cached["sections"] == original["sections"]
    monkeypatch.setattr(sotp_valuer, "_capm_cost_of_equity", lambda *a, **k: (0.12, "synthetic"))
    read = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert read["stale"] is True
    assert read["headline"] == original["headline"]
    assert read["sections"] == original["sections"]


def _qualitative():
    from tests.test_irr_tipo_empresa import _runway_val

    val = _runway_val()
    val["fingerprint"] = "qualitative"
    return thesis.ThesisContext("TEST", "Test SA", val, [], [], thesis.kill_switches(val, []), None, [])


@pytest.mark.parametrize("nested", [False, True])
def test_no_pide_ni_acepta_reparto_sin_escenarios_y_preserva_la_lectura(store, monkeypatch, nested):
    db, company, _ = store
    requested = []
    prose = "El negocio depende de renovar sus contratos."

    async def provider(system, user, max_tokens, task):
        sections = json.loads(user)["secciones"]
        if task.endswith("_b"):
            guide = next(s["guia_analitica"] for s in sections if s["clave"] == "valoracion")
            requested.append('"probabilidades"' in system or "probabilidades elegidas" in guide)
        reply = {"sections": {s["clave"]: prose for s in sections}}
        (reply["sections"] if nested else reply).update(probabilidades="sesgo_bajista", probabilidades_razon="riesgo")
        return json.dumps(reply)

    with monkeypatch.context() as patch:
        patch.setattr(thesis, "build_context", lambda *a, **k: _qualitative())
        initial = thesis.generate_thesis_v2(db, company, reasoner=provider)
        cached = thesis.generate_thesis_v2(db, company, reasoner=provider)
        assert requested == [False] and cached["status"] == "cached"
        row = thesis._latest_row(db, company)
        assert row.metadata_["thesis"]["probability_choice"] is None
        assert row.metadata_["thesis"]["probability_reason"] is None
    # Hoy el motor sí puede proyectar. El informe histórico no adopta el modelo de hoy.
    historical = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert historical["stale"] is True
    for report in (initial, cached, historical):
        assert report["probability_status"] == "not_applicable"
        assert report["probability_choice"] is report["probability_reason"] is None
        assert report["valuation_reason"] == "sin beneficio"
        assert all(s["text"] == prose for s in report["sections"])
        assert report["headline"]["tir10"] is None


@pytest.mark.parametrize("keep_tables", [False, True])
def test_un_reparto_antiguo_inaplicable_no_se_pinta_ni_se_reescribe(store, monkeypatch, keep_tables):
    db, company, _ = store
    with monkeypatch.context() as patch:
        patch.setattr(thesis, "build_context", lambda *a, **k: _qualitative())
        _generate(db, company)
    row = thesis._latest_row(db, company)
    old = deepcopy(row.metadata_)
    old["thesis"].update(probability_choice="uniforme", probability_reason="sin sesgo")
    if not keep_tables:
        old.pop("tables")
    row.metadata_ = old
    db.commit()
    report = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert report["probability_status"] == "not_applicable"
    assert report["probability_choice"] is report["probability_reason"] is None
    assert all(t["title"] != "Escenarios" for s in report["sections"] for t in s["tables"])
    assert thesis._latest_row(db, company).metadata_ == old


def test_reparto_valido_sobrevive_al_cambio_de_metodo(store, monkeypatch):
    db, company, _ = store
    original = _generate(db, company)
    monkeypatch.setattr(thesis, "build_context", lambda *a, **k: _qualitative())
    report = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert report["stale"] and report["probability_status"] == "selected"
    assert report["probability_choice"] == original["probability_choice"] == "sesgo_bajista"
    assert report["headline"] == original["headline"] and report["valuation_reason"] is None


def test_sin_eleccion_del_redactor_no_se_le_atribuye_el_reparto_por_defecto(store):
    db, company, _ = store

    async def provider(system, user, max_tokens, task):
        sections = json.loads(user)["secciones"]
        return json.dumps({"sections": {s["clave"]: "Importa la conversión de caja." for s in sections}})

    thesis.generate_thesis_v2(db, company, reasoner=provider)
    report = get_thesis_v2(company.ticker, db=db)["thesis"]
    assert report["probability_status"] == "absent"
    assert report["probability_choice"] is report["probability_reason"] is None
    assert report["headline"]["tir10"] is not None
