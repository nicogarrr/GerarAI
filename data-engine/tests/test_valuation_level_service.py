"""Servicio de niveles por valoracion: estado, aviso al subir, idempotencia mensual."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import (
    Base,
    Company,
    ResearchAlert,
    Tenant,
    ValuationLevelState,
    WatchItem,
)
from app.services.valuation_level_provider import ValuationSnapshot
from app.services.valuation_level_service import evaluate_valuation_levels

NOW = datetime(2026, 12, 4, 23, 30, tzinfo=UTC)
TODAY = date(2026, 12, 4)


def _snap(
    *,
    fair_value: float | None = 100.0,
    price: float | None = 60.0,
    stale: bool = False,
    source: str = "tesis",
    price_as_of: date | None = TODAY,
) -> ValuationSnapshot:
    return ValuationSnapshot(
        fair_value=fair_value,
        fair_value_as_of=date(2026, 12, 1),
        fair_value_source=source,
        fair_value_stale=stale,
        price=price,
        price_as_of=price_as_of,
        price_source="market_prices",
        currency="USD",
        thesis_version=3,
    )


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("VALUATION_ALERTS_ENABLED", "true")
    monkeypatch.setenv("VALUATION_ALERT_CHANNELS", "in_app,email")
    get_settings.cache_clear()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Tenant(id=1, external_id="t-val", name="t"))
        session.commit()
        session.info["tenant_id"] = 1
        session.info["user_id"] = "u-1"
        yield session


def _company(db, ticker, *, currency="USD"):
    company = Company(
        ticker=ticker, name=f"{ticker} Inc", exchange="NASDAQ", currency=currency,
        sector="x", industry="x", company_type="x", valuation_model="x",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _watch(db, symbol):
    db.add(WatchItem(tenant_id=1, symbol=symbol))
    db.commit()


def _run(db, snapshots):
    return evaluate_valuation_levels(db, now=NOW, today=TODAY, snapshots=snapshots)


def _alerts(db) -> list[ResearchAlert]:
    return list(
        db.scalars(
            select(ResearchAlert)
            .where(ResearchAlert.alert_type == "valuation_level")
            .order_by(ResearchAlert.id)
        )
    )


def _state(db, symbol) -> ValuationLevelState:
    row = db.scalar(select(ValuationLevelState).where(ValuationLevelState.symbol == symbol))
    assert row is not None
    return row


def test_first_reading_at_level_three_alerts_and_persists_state(db):
    _company(db, "UBER")
    _watch(db, "UBER")
    summary = _run(db, {"UBER": _snap()})  # margen 40 % -> nivel 3
    assert summary["evaluated"] == 1 and summary["skipped"] == []
    assert len(summary["alerted"]) == 1 and summary["alerted"][0]["symbol"] == "UBER"
    state = _state(db, "UBER")
    assert (state.level, state.last_alerted_level, state.last_alerted_period) == (3, 3, "2026-12")
    assert state.margin == Decimal("0.4") and state.fair_value == Decimal("100")
    assert state.fair_value_source == "tesis" and state.status == "confirmed"
    alerts = _alerts(db)
    assert len(alerts) == 1
    assert alerts[0].title == "UBER entra en nivel 3 por valoración"
    assert alerts[0].metadata_["valuation"]["margin"] == pytest.approx(0.40)
    assert "por valoración" in alerts[0].message


def test_same_level_same_month_is_idempotent(db):
    _company(db, "UBER")
    _watch(db, "UBER")
    _run(db, {"UBER": _snap()})
    summary = _run(db, {"UBER": _snap()})
    assert summary["alerted"] == [] and len(_alerts(db)) == 1
    assert _state(db, "UBER").level == 3


def test_rise_after_drop_alerts_again(db):
    _company(db, "UBER")
    _watch(db, "UBER")
    _run(db, {"UBER": _snap()})
    _run(db, {"UBER": _snap(price=95.0)})  # margen 5 % -> nivel 1, sin aviso
    assert len(_alerts(db)) == 1  # la bajada no avisa ni borra el aviso anterior
    assert _state(db, "UBER").level == 1
    summary = _run(db, {"UBER": _snap(price=75.0)})  # margen 25 % -> nivel 2
    assert len(summary["alerted"]) == 1
    assert len(_alerts(db)) == 2
    assert _alerts(db)[-1].title == "UBER entra en nivel 2 por valoración"


def test_no_publishable_fair_value_means_no_state_and_no_alert(db):
    _company(db, "UBER")
    _watch(db, "UBER")
    summary = _run(db, {"UBER": _snap(fair_value=None)})
    assert summary["evaluated"] == 0 and summary["alerted"] == []
    assert summary["skipped"] == [{"symbol": "UBER", "reason": "sin_valor_justo"}]
    assert db.scalar(select(ValuationLevelState)) is None
    assert _alerts(db) == []


def test_stale_fair_value_never_produces_a_level(db):
    _company(db, "UBER")
    _watch(db, "UBER")
    summary = _run(db, {"UBER": _snap(stale=True)})
    assert summary["evaluated"] == 0 and summary["alerted"] == []
    assert summary["skipped"] == [{"symbol": "UBER", "reason": "valor_desactualizado"}]
    assert db.scalar(select(ValuationLevelState)) is None


def test_alerts_disabled_still_evaluates_and_persists_state(db, monkeypatch):
    monkeypatch.setenv("VALUATION_ALERTS_ENABLED", "false")
    get_settings.cache_clear()
    _company(db, "UBER")
    _watch(db, "UBER")
    summary = _run(db, {"UBER": _snap()})
    assert summary["alerts_enabled"] is False
    assert summary["evaluated"] == 1 and summary["alerted"] == []
    assert _alerts(db) == [] and _state(db, "UBER").level == 3


def test_untracked_symbol_state_is_removed(db):
    _company(db, "UBER")
    _watch(db, "UBER")
    _run(db, {"UBER": _snap()})
    db.execute(delete(WatchItem).where(WatchItem.symbol == "UBER"))
    db.commit()
    _run(db, {})
    assert db.scalar(select(ValuationLevelState)) is None


def test_two_tenants_same_ticker_both_alert(db):
    """Aislamiento: dos tenants siguen el MISMO ticker y cada uno recibe su aviso.

    La deduplicacion por huella y el estado cargado son por tenant: sin ese
    filtro, la corrida del tenant 2 veria la alerta o el estado del tenant 1
    y se callaria su aviso (mutante: quitar tenant_filters del exists o del
    cargador de estados -> este test se pone rojo).
    """
    # Siembra multi-tenant SIN contexto de sesion: el guard de escritura
    # (database.py) rechaza filas tenant-owned con tenant distinto al de la
    # sesion; sin contexto y sin auth obligatoria las acepta con su tenant_id.
    db.info.pop("tenant_id")
    db.add(Tenant(id=2, external_id="t-val-2", name="t2"))
    company = _company(db, "UBER")
    db.add(WatchItem(tenant_id=1, symbol="UBER"))
    db.add(WatchItem(tenant_id=2, symbol="UBER"))
    db.commit()
    assert company.id is not None

    db.info["tenant_id"] = 1
    first = _run(db, {"UBER": _snap()})
    assert len(first["alerted"]) == 1

    db.info["tenant_id"] = 2
    second = _run(db, {"UBER": _snap()})
    assert len(second["alerted"]) == 1, "el tenant 2 debe avisar aunque el tenant 1 ya aviso del mismo ticker"

    # Las SELECT van auto-scopeadas al tenant de la sesion: para contar las
    # filas de AMBOS tenants se quita el contexto (sin auth obligatoria, las
    # consultas sin scope ven todo: comportamiento legacy de tenant_filters).
    db.info.pop("tenant_id")
    alerts = _alerts(db)
    assert len(alerts) == 2
    assert sorted(a.tenant_id for a in alerts) == [1, 2]
    states = list(db.scalars(select(ValuationLevelState).order_by(ValuationLevelState.tenant_id)))
    assert [(s.tenant_id, s.symbol, s.level) for s in states] == [(1, "UBER", 3), (2, "UBER", 3)]


def test_enabling_alerts_notifies_the_first_existing_level(db, monkeypatch):
    """Transicion avisos off->on: al encender, el primer nivel existente SI avisa.

    Con los avisos apagados se evalua y se guarda el estado en silencio
    (decision ya pineada en test_alerts_disabled_still_evaluates_and_persists_state).
    Si al encenderlos el nivel guardado nunca se aviso, el primer nivel
    existente sale como aviso una unica vez (decision de producto 2026-12-08:
    encender los avisos no debe tragar el nivel vigente). La repeticion el
    mismo mes sigue siendo idempotente, y un nivel que ya se aviso antes de
    apagar no se reavisa (last_alerted_level no es NULL).
    """
    monkeypatch.setenv("VALUATION_ALERTS_ENABLED", "false")
    get_settings.cache_clear()
    _company(db, "UBER")
    _watch(db, "UBER")
    silent = _run(db, {"UBER": _snap()})  # nivel 3 guardado, avisos apagados
    assert silent["alerted"] == [] and _alerts(db) == []
    assert _state(db, "UBER").level == 3

    monkeypatch.setenv("VALUATION_ALERTS_ENABLED", "true")
    get_settings.cache_clear()
    enabled = _run(db, {"UBER": _snap()})
    assert len(enabled["alerted"]) == 1, "al encender, el nivel 3 vigente nunca avisado debe salir"
    alerts = _alerts(db)
    assert len(alerts) == 1 and alerts[0].title == "UBER entra en nivel 3 por valoración"
    assert alerts[0].metadata_["valuation"]["previous_level"] is None  # nunca hubo aviso previo
    state = _state(db, "UBER")
    assert (state.last_alerted_level, state.last_alerted_period) == (3, "2026-12")

    repeat = _run(db, {"UBER": _snap()})
    assert repeat["alerted"] == [] and len(_alerts(db)) == 1  # idempotente el mismo mes


def test_decision_unit_projection_does_not_change_legacy_alert_input(db):
    from app.models import MarketPrice, ValuationModel, ValuationOutput
    from app.services import fair_value_service as fvs
    from app.services.valuation_level_service import _default_snapshots

    company = _company(db, 'UNIT', currency='USD')
    model = ValuationModel(company_id=company.id, model_type='dcf', version=1, status='final', calculation_trace={})
    db.add(model)
    db.flush()
    db.add_all([
        ValuationOutput(valuation_model_id=model.id, scenario='base', value_per_share=100,
                        output_payload={'expected_value': 100, 'value_currency': 'EUR', 'value_per_share_basis': 'ordinary_share'}),
        MarketPrice(company_id=company.id, date=TODAY, close=70, quote_currency='USD', source='yfinance'),
    ])
    db.commit()
    legacy = fvs.resolve_fair_values(db, [company])[company.id]
    assert legacy['currency'] == 'USD' and 'share_basis' not in legacy
    decision = fvs.resolve_fair_value(db, company, live=False, decision_units=True)
    assert decision['currency'] == 'EUR' and decision['share_basis'] == 'ordinary_share'
    snapshot = _default_snapshots(db, [company], today=TODAY)['UNIT']
    # Documents existing risk: legacy alert code sees the old USD label and
    # remains unable to detect this FX mismatch, not a new decision contract.
    assert (snapshot.fair_value, snapshot.price, snapshot.currency) == (100, 70, 'USD')


def test_implausible_fair_value_clears_previous_level_state(db):
    # A21: un valor 26x el precio no es nivel 4, y el nivel guardado de
    # la pasada anterior no puede seguir mostrandose como vigente.
    _company(db, "PRM")
    _watch(db, "PRM")
    _run(db, {"PRM": _snap(fair_value=100.0, price=40.0)})
    assert _state(db, "PRM").level == 4
    summary = _run(db, {"PRM": _snap(fair_value=322.04, price=12.0, source="motor")})
    assert summary["evaluated"] == 0 and summary["alerted"] == []
    assert summary["skipped"] == [{"symbol": "PRM", "reason": "valor_no_plausible"}]
    assert db.scalar(select(ValuationLevelState)) is None


def test_stale_fair_value_clears_previous_level_state(db):
    _company(db, "UBER")
    _watch(db, "UBER")
    _run(db, {"UBER": _snap()})
    assert _state(db, "UBER").level == 3
    summary = _run(db, {"UBER": _snap(stale=True)})
    assert summary["skipped"] == [{"symbol": "UBER", "reason": "valor_desactualizado"}]
    assert db.scalar(select(ValuationLevelState)) is None
