"""P3: cableado de simulación, universo point-in-time y comparación."""
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import Tenant
from app.models.entities import Company, CorporateAction, MarketPrice
from app.models.paper_trading import PaperTrade
from app.services.paper_corporate_actions_service import sync_corporate_actions
from app.services.strategy_lab_comparison import compare_verdicts
from app.services.strategy_lab_lote import _metricas
from app.services.strategy_lab_universe import point_in_time_universe


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        session.add(Tenant(id=1, external_id="a")); session.commit()
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


def _company(db, ticker, delisted=None, first=None):
    row = Company(ticker=ticker, name=ticker, exchange="NASDAQ", company_type="large_cap",
                  valuation_model="dcf", delisted_at=delisted)
    db.add(row); db.flush()
    if first:
        db.add(MarketPrice(company_id=row.id, date=first, close=Decimal(10),
                           adj_close=Decimal(10), source="test"))
    db.flush()
    return row


def test_universe_point_in_time_includes_delisted_excludes_future(db):
    _company(db, "VIVA", first=date(2020, 1, 2))
    _company(db, "QUEBRADA", delisted=datetime(2023, 6, 1, tzinfo=UTC), first=date(2020, 1, 2))
    _company(db, "FUTURA", first=date(2024, 1, 2))
    _company(db, "SINBARRAS")
    out = point_in_time_universe(db, date(2022, 1, 3))
    tickers = {m["ticker"] for m in out["miembros"]}
    assert tickers == {"VIVA", "QUEBRADA"}  # deslistada dentro mientras cotizaba
    assert out["deslistadas_incluidas"] == 1
    assert out["excluidas_aun_no_cotizaban"] == 1
    assert out["sin_ninguna_barra"] == 1
    assert out["sesgo_supervivencia"] == "PARCIAL"
    later = point_in_time_universe(db, date(2024, 6, 3))
    assert {m["ticker"] for m in later["miembros"]} == {"VIVA", "FUTURA"}
    assert later["excluidas_ya_deslistadas"] == 1


def test_comparison_ranks_and_keeps_missing_last():
    rows = [
        {"estrategia": "b", "veredicto": "ok", "as_of": "2026-01-01",
         "lote": {"metricas": {"sharpe": 0.5, "vol_anual": 0.2, "dd_max": -0.3,
                               "meses_positivos_pct": 0.6, "n": 500}}},
        {"estrategia": "a", "veredicto": "ok", "as_of": "2026-01-01",
         "lote": {"metricas": {"sharpe": 1.0, "vol_anual": 0.1, "dd_max": -0.1, "n": 500},
                  "estabilidad_tramos": {"segmentos": [0.5, -0.2, 0.8, 0.1],
                                         "peor_sharpe": -0.2, "fraccion_positiva": 0.75}}},
        {"estrategia": "a", "veredicto": "viejo", "as_of": "2025-01-01", "lote": {"metricas": {"sharpe": 9}}},
        {"estrategia": "c", "veredicto": "sin_datos", "as_of": None, "lote": None},
    ]
    out = compare_verdicts(rows)
    assert [f["estrategia"] for f in out["estrategias"]] == ["a", "b", "c"]
    assert out["estrategias"][0]["meses_positivos_pct"] is None  # N/D, nunca 0
    assert out["estrategias"][2]["sin_metricas"] is True
    assert out["estrategias"][0]["estabilidad_tramos"] == {
        "fraccion_positiva": 0.75, "peor_sharpe": -0.2, "segmentos": 4}
    assert out["estrategias"][1]["estabilidad_tramos"] is None  # veredicto viejo: N/D


def test_metricas_consistency_months():
    fechas = [date(2026, 1, 5), date(2026, 1, 6), date(2026, 2, 2)]
    m = _metricas([0.10, -0.05, -0.02], fechas)
    assert m["meses"] == 2 and m["meses_positivos_pct"] == 0.5
    assert m["peor_mes"] == pytest.approx(-0.02)
    assert _metricas([0.01])["meses_positivos_pct"] is None


def test_paper_merger_freezes_without_inventing_terms(db):
    co = _company(db, "FUSIONADA", first=date(2020, 1, 2))
    trade = PaperTrade(proposal_key="k1", ticker="FUSIONADA", direction="long", horizon="long",
                       conviction=Decimal("0.5"), thesis="tesis de prueba", inference_basis="prueba", proposed_entry=Decimal(10), stop=Decimal(8),
                       target=Decimal(14), quantity=Decimal(10), status="open",
                       entry_price=Decimal(10), entry_at=datetime(2026, 1, 5, tzinfo=UTC),
                       currency="USD", mark_price=Decimal(11),
                       mark_at=datetime(2026, 2, 1, tzinfo=UTC), price_source="yahoo_finance_spot")
    trade.tenant_id = 1
    db.add(trade)
    action = CorporateAction(company_id=co.id, action_type="merger",
                             effective_date=date(2026, 3, 2), ratio=Decimal(1),
                             description="", source="manual")
    action.tenant_id = 1
    db.add(action); db.flush()
    assert sync_corporate_actions(db, trade) is True
    assert trade.corporate_action_warning == "merger_sin_ajustar"
    assert trade.mark_price is None and trade.quantity == Decimal(10)  # sin ajuste inventado
    assert sync_corporate_actions(db, trade) is False  # idempotente
