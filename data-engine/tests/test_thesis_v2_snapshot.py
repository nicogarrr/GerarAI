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
