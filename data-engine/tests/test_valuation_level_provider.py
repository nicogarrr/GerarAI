"""Niveles por valoracion: margen de seguridad -> nivel 1-4 (PR niveles-valoracion)."""

from __future__ import annotations

from datetime import date

import pytest

from app.services.valuation_level_provider import (
    RULE_SOURCE,
    ValuationLevelParams,
    ValuationLevelProvider,
    ValuationSnapshot,
    margin_of_safety,
    margin_to_level,
)

D = date(2026, 12, 4)  # viernes: cierre de hoy
OLD = date(2026, 12, 3)


def _snap(
    *,
    fair_value: float | None = 100.0,
    price: float | None = 60.0,
    stale: bool = False,
    source: str = "tesis",
    price_as_of: date | None = D,
    fair_value_as_of: date | None = D,
) -> ValuationSnapshot:
    return ValuationSnapshot(
        fair_value=fair_value,
        fair_value_as_of=fair_value_as_of,
        fair_value_source=source,
        fair_value_stale=stale,
        price=price,
        price_as_of=price_as_of,
        price_source="market_prices",
        currency="USD",
        thesis_version=3,
    )


def test_margin_of_safety_uses_value_minus_price_over_value() -> None:
    assert margin_of_safety(100.0, 80.0) == pytest.approx(0.20)
    assert margin_of_safety(100.0, 100.0) == pytest.approx(0.0)
    assert margin_of_safety(100.0, 120.0) == pytest.approx(-0.20)


@pytest.mark.parametrize(
    ("fair_value", "price"),
    [(None, 60.0), (100.0, None), (0.0, 60.0), (-5.0, 60.0), (100.0, 0.0), (100.0, -1.0)],
)
def test_margin_of_safety_is_none_without_a_comparable_figure(fair_value, price) -> None:
    assert margin_of_safety(fair_value, price) is None


@pytest.mark.parametrize(
    ("margin", "level"),
    [
        (0.50, 4),  # empate en el umbral: sube al nivel superior
        (0.4999, 3),
        (0.35, 3),  # empate en el umbral: sube al nivel superior
        (0.3499, 2),
        (0.20, 2),  # empate en el umbral: sube al nivel superior
        (0.1999, 1),
        (0.0, 1),
        (-0.10, 1),  # precio por encima del valor justo: nivel normal
    ],
)
def test_margin_to_level_boundaries_and_ties(margin, level) -> None:
    assert margin_to_level(margin) == level


@pytest.mark.parametrize(
    "margins",
    [
        (0.35, 0.35, 0.50),  # empate: sin orden estricto
        (0.50, 0.35, 0.20),  # desordenados
        (0.0, 0.35, 0.50),  # fuera de (0, 1)
        (0.20, 0.35, 1.0),  # fuera de (0, 1)
    ],
)
def test_unordered_or_out_of_range_thresholds_are_rejected(margins) -> None:
    with pytest.raises(ValueError):
        ValuationLevelParams(
            level2_margin=margins[0], level3_margin=margins[1], level4_margin=margins[2]
        )


def test_custom_thresholds_move_the_cut() -> None:
    params = ValuationLevelParams(level2_margin=0.10, level3_margin=0.20, level4_margin=0.30)
    assert margin_to_level(0.25, params) == 3
    assert margin_to_level(0.25) == 2


def test_provider_reading_carries_level_rule_and_today_close() -> None:
    provider = ValuationLevelProvider(load_snapshot=lambda _t: _snap(), today=D)
    reading = provider.read("uber")
    assert reading.ticker == "UBER" and reading.level == 3
    assert reading.rule_source == RULE_SOURCE and "valor" in RULE_SOURCE.lower()
    assert reading.model_version == "valuation-levels-v1"
    assert reading.status == "confirmed" and reading.close == 60.0
    assert reading.signal_date == D and reading.data_as_of == D
    assert "tesis" in reading.data_source


def test_provider_reading_is_provisional_when_close_is_not_today() -> None:
    provider = ValuationLevelProvider(load_snapshot=lambda _t: _snap(price_as_of=OLD), today=D)
    reading = provider.read("UBER")
    assert reading.status == "provisional" and reading.signal_date == OLD


def test_provider_returns_none_without_publishable_fair_value() -> None:
    cases = [
        lambda _t: None,
        lambda _t: _snap(fair_value=None),
        lambda _t: _snap(stale=True),  # tesis antigua o desplazada: jamas un nivel con datos viejos
        lambda _t: _snap(price=None),
        lambda _t: _snap(fair_value=0.0),
    ]
    for load in cases:
        assert ValuationLevelProvider(load_snapshot=load, today=D).read("UBER") is None


def test_provider_reading_is_valid_for_entry_level_skeleton() -> None:
    ela = pytest.importorskip("app.services.entry_level_alerts")
    provider = ValuationLevelProvider(load_snapshot=lambda _t: _snap(), today=D)
    reading = provider.read("uber")
    events, state = ela.plan_events(1, [reading], {})
    assert len(events) == 1 and state == {"UBER": 3}
    assert events[0].reading.rule_source == RULE_SOURCE
    # Misma lectura otro dia del mismo mes: idempotente, sin segundo aviso.
    events2, state2 = ela.plan_events(1, [provider.read("UBER")], state)
    assert events2 == [] and state2 == state


def test_provider_returns_none_outside_plausibility_band() -> None:
    # A21 prod: PRM valor 322 frente a cierre 12 (26x) salia nivel 4
    # «descuento excepcional»; INTC orientativo 3,02 frente a 53 (0,06x)
    # nivel 1. Fuera de la banda 0,2x-5x del motor no hay lectura.
    for fair_value, price in [(322.04, 12.0), (2320.52, 174.56), (3.02, 53.28)]:
        provider = ValuationLevelProvider(
            load_snapshot=lambda _t, fv=fair_value, p=price: _snap(fair_value=fv, price=p),
            today=D,
        )
        assert provider.read("PRM") is None


def test_provider_reading_at_plausibility_band_edges() -> None:
    # Bordes incluidos, como plausibility_warning: 5x y 0,2x dan lectura.
    # 2,4/12 es 0,2x exacto pero 0,19999999999999998 en binario: el borde
    # documentado como incluido no puede depender de la representacion.
    for fair_value, price, level in [(500.0, 100.0, 4), (20.0, 100.0, 1), (2.4, 12.0, 1)]:
        provider = ValuationLevelProvider(
            load_snapshot=lambda _t, fv=fair_value, p=price: _snap(fair_value=fv, price=p),
            today=D,
        )
        reading = provider.read("EDGE")
        assert reading is not None and reading.level == level


def test_plausibility_band_matches_engine_band() -> None:
    from app.services.valuation_level_provider import PLAUSIBILITY_BAND
    from app.valuation.normalized_fcf import PLAUSIBILITY_BAND as ENGINE_BAND

    assert PLAUSIBILITY_BAND == ENGINE_BAND


@pytest.mark.parametrize('value', [10.0, 600.0])
def test_extreme_ratio_does_not_generate_a_valuation_level(value):
    assert margin_of_safety(value, 100.0) is None
    reading = ValuationLevelProvider(load_snapshot=lambda _: _snap(fair_value=value, price=100.0), today=D).read('uber')
    assert reading is None
