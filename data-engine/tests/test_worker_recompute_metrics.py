"""Actor recompute_fundamental_metrics y su encadenado por chunks.

Contratos fijados:
- el chunk siguiente NO pasa por la admision acotada de la cola KPI: si el
  send inmediato lanza QueueCapacityError se reenvia con delay (mismo
  cursor y limite), nunca se pierde el barrido;
- solo se encadena cuando el chunk sale lleno (len == limit) y NO hay
  ticker concreto: un barrido de una empresa nunca se auto-encola;
- una empresa que falla no frena el barrido: rollback, error anotado y
  status partial;
- un fallo de sesion pasa por _handle_actor_error (payload estructurado).

Run from data-engine/:
    pytest tests/test_worker_recompute_metrics.py -v
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.workers import dramatiq_app as worker
from app.workers.bounded_broker import QueueCapacityError


@pytest.fixture()
def env(monkeypatch):
    e = SimpleNamespace(
        db=MagicMock(),
        rolled=[],
        handled=[],
        chained=[],
        session_error=None,
    )
    e.db.info = {"tenant_id": 1}

    def session(tenant, user):
        if e.session_error:
            raise e.session_error
        return e.db

    def handle(actor, exc, **ctx):
        e.handled.append((actor, exc, ctx))
        return {"status": "error", "actor": actor, "error": {"type": type(exc).__name__}}

    monkeypatch.setattr(worker, "_session", session)
    monkeypatch.setattr(worker, "_rollback", lambda db: e.rolled.append(db))
    monkeypatch.setattr(worker, "_handle_actor_error", handle)
    monkeypatch.setattr(worker, "_send_next_recompute_chunk", lambda *a: e.chained.append(a))
    return e


def _patch_services(monkeypatch, calculate):
    """MetricCalculationService y market cap derivado, sin hechos reales.

    El refresh de inputs WACC queda apagado por defecto (stale=False): los
    tests del actor no tocan red; su comportamiento se fija en los tests
    wacc_* de mas abajo."""
    class Service:
        def calculate_all(self, db, company, persist):
            return calculate(company)

    monkeypatch.setattr("app.services.metric_calculation_service.MetricCalculationService", Service)
    monkeypatch.setattr(
        "app.services.derived_market_cap_service.refresh_derived_market_cap",
        lambda db, company, ttl=None: {"status": "ok"},
    )
    monkeypatch.setattr(worker, "_wacc_inputs_stale", lambda db, company: False)


def _patch_wacc_refresh(monkeypatch, outcome=None, error=None):
    """WaccInputService.refresh stub: devuelve outcome o lanza error."""
    calls = []

    class WaccStub:
        async def refresh(self, db, company, *, shared=None):
            calls.append({"ticker": company.ticker, "shared": shared})
            if error is not None:
                raise error
            return outcome if outcome is not None else {"status": "refreshed", "missing": []}

    monkeypatch.setattr("app.services.wacc_input_service.WaccInputService", WaccStub)
    return calls


def _companies(env, tickers):
    env.db.scalars.return_value.all.return_value = [SimpleNamespace(ticker=t) for t in tickers]


# --- _send_next_recompute_chunk ---------------------------------------------


def test_send_next_chunk_inmediato_sin_delay(monkeypatch):
    sent, delayed = [], []
    monkeypatch.setattr(worker.recompute_fundamental_metrics, "send", lambda *a, **kw: sent.append((a, kw)))
    monkeypatch.setattr(
        worker.recompute_fundamental_metrics, "send_with_options",
        lambda *a, **kw: delayed.append((a, kw)),
    )

    worker._send_next_recompute_chunk(1, "u", "AAA", 50)

    assert sent == [((1, "u"), {"start_from": "AAA", "limit": 50})]
    assert delayed == []


def test_send_next_chunk_cola_llena_difiere_mismo_cursor(monkeypatch):
    delayed = []

    def full(*a, **kw):
        raise QueueCapacityError("kpis llena")

    monkeypatch.setattr(worker.recompute_fundamental_metrics, "send", full)
    monkeypatch.setattr(
        worker.recompute_fundamental_metrics, "send_with_options",
        lambda *a, **kw: delayed.append((a, kw)),
    )

    worker._send_next_recompute_chunk(1, "u", "AAA", 50)

    assert delayed == [(
        (),
        {"args": (1, "u"), "kwargs": {"start_from": "AAA", "limit": 50},
         "delay": worker.RECOMPUTE_CHAIN_DELAY_MS},
    )]


# --- actor -------------------------------------------------------------------


def test_chunk_parcial_no_encadena(env, monkeypatch):
    _companies(env, ["AAA"])
    _patch_services(monkeypatch, lambda company: [SimpleNamespace(status="ok")])

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=5)

    assert out["status"] == "ok"
    assert out["companies_processed"] == 1
    assert out["metric_statuses"] == {"ok": 1}
    assert out["next_start_from"] is None
    assert env.chained == []
    env.db.close.assert_called_once_with()


def test_chunk_lleno_encadena_desde_el_ultimo_ticker(env, monkeypatch):
    _companies(env, ["AAA", "BBB"])
    _patch_services(monkeypatch, lambda company: [SimpleNamespace(status="ok")])

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=2)

    assert out["next_start_from"] == "BBB"
    assert env.chained == [(1, "u", "BBB", 2)]


def test_ticker_concreto_nunca_encadena(env, monkeypatch):
    _companies(env, ["AAA", "AAB"])
    _patch_services(monkeypatch, lambda company: [SimpleNamespace(status="ok")])

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", ticker="aaa", limit=2)

    assert out["next_start_from"] is None
    assert env.chained == []


def test_empresa_que_falla_no_frena_el_barrido(env, monkeypatch):
    _companies(env, ["AAA", "BBB"])
    boom = KeyError("hechos incoherentes")

    def calculate(company):
        if company.ticker == "AAA":
            raise boom
        return [SimpleNamespace(status="ok"), SimpleNamespace(status="unavailable")]

    _patch_services(monkeypatch, calculate)

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=5)

    assert out["status"] == "partial"
    assert out["companies_processed"] == 1
    assert out["metric_statuses"] == {"ok": 1, "unavailable": 1}
    assert out["errors"] == [{"ticker": "AAA", "type": "KeyError", "message": str(boom)[:200]}]
    assert env.rolled == [env.db]
    env.db.close.assert_called_once_with()


def test_todas_fallan_status_error(env, monkeypatch):
    _companies(env, ["AAA"])

    def calculate(company):
        raise ValueError("sin periodos")

    _patch_services(monkeypatch, calculate)

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=5)

    assert out["status"] == "error"
    assert out["companies_processed"] == 0


def test_error_de_sesion_es_estructurado(env):
    env.session_error = ValueError("tenant_id and user_id are required for background jobs")

    out = worker.recompute_fundamental_metrics.fn(tenant_id=None, user_id=None)

    assert out["status"] == "error"
    assert env.handled and isinstance(env.handled[0][1], ValueError)


# --- refresh de inputs WACC en el barrido ------------------------------------


def test_wacc_inputs_stale_se_refrescan_con_cache_compartida(env, monkeypatch):
    _companies(env, ["AAA", "BBB"])
    _patch_services(monkeypatch, lambda company: [SimpleNamespace(status="ok")])
    monkeypatch.setattr(worker, "_wacc_inputs_stale", lambda db, company: True)
    calls = _patch_wacc_refresh(monkeypatch)

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=5)

    assert out["wacc_inputs"] == {"ok": 2}
    assert [c["ticker"] for c in calls] == ["AAA", "BBB"]
    # La cache del chunk es UNICA y se reutiliza entre empresas (FRED/ERP
    # se piden una vez por chunk, no una por empresa).
    assert calls[0]["shared"] is not None and calls[0]["shared"] is calls[1]["shared"]


def test_wacc_refresh_con_missing_inputs_se_cuenta(env, monkeypatch):
    _companies(env, ["AAA"])
    _patch_services(monkeypatch, lambda company: [SimpleNamespace(status="ok")])
    monkeypatch.setattr(worker, "_wacc_inputs_stale", lambda db, company: True)
    _patch_wacc_refresh(monkeypatch, outcome={"status": "refreshed", "missing": ["beta"]})

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=5)

    assert out["wacc_inputs"] == {"missing_inputs": 1}
    assert out["companies_processed"] == 1


def test_wacc_refresh_fallo_no_frena_el_calculo(env, monkeypatch):
    _companies(env, ["AAA"])
    _patch_services(monkeypatch, lambda company: [SimpleNamespace(status="ok")])
    monkeypatch.setattr(worker, "_wacc_inputs_stale", lambda db, company: True)
    _patch_wacc_refresh(monkeypatch, error=RuntimeError("red caida"))

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=5)

    assert out["status"] == "ok"
    assert out["companies_processed"] == 1
    assert out["wacc_inputs"] == {"error": 1}


def test_wacc_sweep_deshabilitado_por_env(env, monkeypatch):
    _companies(env, ["AAA"])
    _patch_services(monkeypatch, lambda company: [SimpleNamespace(status="ok")])
    monkeypatch.setattr(worker, "_wacc_inputs_stale", lambda db, company: True)
    calls = _patch_wacc_refresh(monkeypatch)
    monkeypatch.setenv("WACC_INPUT_SWEEP", "0")

    out = worker.recompute_fundamental_metrics.fn(tenant_id=1, user_id="u", limit=5)

    assert calls == []
    assert out["wacc_inputs"] == {}


def _stale_env():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = 1
    return db


def _stale_company(db, ticker="AAA", currency="USD"):
    from app.models.entities import Company

    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency=currency,
        sector="S", industry="I", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _stale_fact(db, company, metric, period):
    from app.models.entities import FinancialFact

    db.add(FinancialFact(
        company_id=company.id, metric=metric, value=1, unit="decimal",
        period=period, source_type="test", is_reported=True, is_adjusted=False,
        confidence=1, tenant_id=1,
    ))
    db.commit()


def _days_ago(n):
    from datetime import date, timedelta

    return (date.today() - timedelta(days=n)).isoformat()


def test_wacc_inputs_stale_sin_hechos_o_periodo_no_fechado():
    db = _stale_env()
    company = _stale_company(db)
    assert worker._wacc_inputs_stale(db, company) is True
    _stale_fact(db, company, "equity_risk_premium", "unknown")
    assert worker._wacc_inputs_stale(db, company) is True


def test_wacc_inputs_stale_falta_erp_aunque_rf_y_beta_esten_frescos():
    """Hallazgo del auditor: rf y beta frescos NO bastan si falta el ERP."""
    db = _stale_env()
    company = _stale_company(db)
    _stale_fact(db, company, "risk_free_rate", _days_ago(0))
    _stale_fact(db, company, "beta", _days_ago(0))
    assert worker._wacc_inputs_stale(db, company) is True


def test_wacc_inputs_stale_erp_fuera_de_ttl():
    db = _stale_env()
    company = _stale_company(db)
    _stale_fact(db, company, "risk_free_rate", _days_ago(0))
    _stale_fact(db, company, "equity_risk_premium", _days_ago(worker.WACC_INPUTS_TTL_DAYS + 1))
    assert worker._wacc_inputs_stale(db, company) is True


def test_wacc_inputs_stale_no_lo_es_con_erp_fresco_y_rf_eur_mensual_antigua():
    """Hallazgo del auditor: la serie EUR (Bund, OCDE) es mensual; su fecha
    de observacion de hace 40 dias NO debe forzar refresco cada noche."""
    db = _stale_env()
    company = _stale_company(db, ticker="BBB", currency="EUR")
    _stale_fact(db, company, "risk_free_rate", _days_ago(40))
    _stale_fact(db, company, "equity_risk_premium", _days_ago(1))
    assert worker._wacc_inputs_stale(db, company) is False


def test_wacc_inputs_stale_rf_ausente_en_divisa_soportada_fuerza_refresco():
    db = _stale_env()
    company = _stale_company(db)
    _stale_fact(db, company, "equity_risk_premium", _days_ago(0))
    assert worker._wacc_inputs_stale(db, company) is True


def test_wacc_inputs_stale_divisa_no_soportada_sin_rf_no_repite():
    """Para otra divisa no existe tasa libre de riesgo: ERP fresco basta."""
    db = _stale_env()
    company = _stale_company(db, ticker="CCC", currency="JPY")
    _stale_fact(db, company, "equity_risk_premium", _days_ago(0))
    assert worker._wacc_inputs_stale(db, company) is False


def test_wacc_inputs_stale_beta_ausente_no_fuerza_refresco():
    """Yahoo puede no dar beta: no se repiten miles de llamadas cada noche."""
    db = _stale_env()
    company = _stale_company(db)
    _stale_fact(db, company, "risk_free_rate", _days_ago(0))
    _stale_fact(db, company, "equity_risk_premium", _days_ago(0))
    assert worker._wacc_inputs_stale(db, company) is False
