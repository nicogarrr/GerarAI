"""Cuota en pausa ≠ error del experto (A21) y la traza buena no se pisa."""

from __future__ import annotations

from app.llm.errors import ProviderHTTPError, ProviderTransportError
from app.services.budget import BudgetExceededError
from app.services.expert_team.pipeline import pipeline_inputs_status
from app.services.expert_team.stage_status import llm_failure_problem, llm_failure_status


def test_quota_and_budget_are_paused_not_error():
    assert llm_failure_status(ProviderHTTPError("opencode-go", 429)) == "paused"
    assert llm_failure_status(ProviderHTTPError("opencode-go", 402)) == "paused"
    assert llm_failure_status(BudgetExceededError("sin saldo")) == "paused"
    assert llm_failure_problem(ProviderHTTPError("opencode-go", 429)) == "llm:paused:ProviderHTTPError"


def test_real_failures_stay_error():
    assert llm_failure_status(ProviderHTTPError("opencode-go", 500)) == "error"
    assert llm_failure_status(ProviderTransportError("opencode-go", "connect_error", 1)) == "error"
    assert llm_failure_status(RuntimeError("boom")) == "error"


def test_pipeline_status_declares_paused():
    assert pipeline_inputs_status({"status": "paused"}, {"status": "no_data"}, []) == "partial"
    assert pipeline_inputs_status({"status": "paused"}, {"status": "paused"}, []) == "paused"
    assert pipeline_inputs_status({"status": "stored"}, {"status": "full_data"}, []) == "ok"
    assert pipeline_inputs_status({"status": "error"}, {"status": "full_data"}, []) == "partial"


def test_paused_run_does_not_overwrite_good_trace():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models import Tenant
    from app.models.entities import Base, Company
    from app.services.expert_team import thesis_v2_experts as x

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="t1"))
        db.flush()
        db.info["tenant_id"] = 1
        company = Company(ticker="PAUSE", name="Pause", exchange="NASDAQ", currency="USD", sector="Tech",
                          industry="Soft", company_type="operating", valuation_model="unassigned",
                          special_sources=[], special_risks=[], factor_tags=[])
        db.add(company)
        db.flush()
        good = {"stages": [{"name": "recopilador", "status": "stored"},
                           {"name": "esceptico", "status": "ok", "beliefs": [{"driver_key": "d1"}]}]}
        paused = {"stages": [{"name": "recopilador", "status": "paused"},
                             {"name": "mezcla_analistas", "status": "full_data"},
                             {"name": "esceptico", "status": "no_data"}]}
        # full_data es aprovechable: esa corrida sí sustituye (la mezcla leyó).
        assert x.store_pipeline(db, company.id, good) is True
        all_paused = {"stages": [{"name": "recopilador", "status": "paused"},
                                 {"name": "esceptico", "status": "no_data"}]}
        assert x.store_pipeline(db, company.id, all_paused) is False
        block = x.expert_block(db, company, 1)
        assert block is not None and block["etapas"]["esceptico"] == "ok"
        assert x.store_pipeline(db, company.id, paused) is True
