"""Ficha de datos clave: PER, capitalizacion y volumen que llegan de Yahoo.

Cada prueba fija una regla de veracidad: un PER negativo o cero no es un PER
(se muestra N/D, no un numero sin sentido), el PER cae a forwardPE solo si el
trailing falta, una capitalizacion no positiva es N/D y el servicio propaga
capitalizacion y volumen a la respuesta.
"""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.services import key_stats_service as svc
from app.services.key_stats_service import KeyStatsService, normalize_yahoo_info

TODAY = date(2026, 11, 30)


def _norm(**info):
    return normalize_yahoo_info(info, TODAY)


# --- PER ---------------------------------------------------------------------

@pytest.mark.parametrize("pe", [0, 0.0, -5.2, -0.01])
def test_non_positive_trailing_pe_is_unknown_not_a_number(pe):
    assert _norm(trailingPE=pe)["provider_pe_ratio"] is None


def test_non_positive_trailing_pe_does_not_fall_back_to_forward_pe():
    # trailing presente (aunque negativo) manda: no se sustituye por otra metrica
    assert _norm(trailingPE=-3, forwardPE=18)["provider_pe_ratio"] is None


def test_positive_trailing_pe_is_kept_and_wins_over_forward():
    assert _norm(trailingPE=24.5, forwardPE=18)["provider_pe_ratio"] == 24.5


@pytest.mark.parametrize("trailing", [None, "N/A", True, float("inf")])
def test_forward_pe_is_the_fallback_only_when_trailing_is_missing(trailing):
    assert _norm(trailingPE=trailing, forwardPE=18.25)["provider_pe_ratio"] == 18.25


def test_missing_both_pe_is_unknown():
    assert _norm()["provider_pe_ratio"] is None
    assert _norm(forwardPE=-2)["provider_pe_ratio"] is None  # el fallback tambien se filtra


# --- capitalizacion y volumen -----------------------------------------------

@pytest.mark.parametrize("value", [0, -1, -2.5e9, None, "x", True, float("nan"), float("inf")])
def test_non_positive_or_invalid_market_cap_is_unknown(value):
    assert _norm(marketCap=value)["market_cap"] is None


def test_positive_market_cap_is_kept():
    assert _norm(marketCap=2.5e12)["market_cap"] == 2.5e12


@pytest.mark.parametrize("key", ["volume", "averageVolume", "sharesOutstanding"])
def test_non_positive_volumes_and_shares_are_unknown(key):
    out = _norm(**{key: 0})
    name = {"volume": "volume", "averageVolume": "avg_volume", "sharesOutstanding": "shares_outstanding"}[key]
    assert out[name] is None
    assert _norm(**{key: 1234})[name] == 1234.0


# --- KeyStatsService.get propaga los campos ---------------------------------

@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(svc, "_own_data", lambda *a: {"found": True, "yahoo": "EXAMPLE", "currency": "USD"})
    info = {
        "currency": "USD", "marketCap": 3.1e12, "volume": 52_000_000, "averageVolume": 61_500_000,
        "trailingPE": -4.0, "forwardPE": 21.5, "trailingEps": 1.9, "sharesOutstanding": 15_000_000_000,
        "dividendRate": 0.96, "trailingAnnualDividendYield": 0.0044, "payoutRatio": 0.15,
    }
    monkeypatch.setattr(svc, "_fetch_yahoo_info", lambda symbol: dict(info))
    return KeyStatsService()


def test_service_propagates_market_cap_and_volume_to_the_response(service):
    stats = asyncio.run(service.get(None, "example"))
    assert stats.market_cap == 3.1e12
    assert stats.volume == 52_000_000
    assert stats.avg_volume == 61_500_000
    assert stats.shares_outstanding == 15_000_000_000
    assert stats.provider_eps_ttm == 1.9 and stats.dividend_rate == 0.96
    assert stats.provider_dividend_yield == 0.0044 and stats.provider_payout_ratio == 0.15
    assert stats.provider_pe_ratio is None  # trailing negativo: N/D, sin caer a forwardPE


def test_service_without_yahoo_leaves_those_fields_empty(service, monkeypatch):
    def fail(symbol):
        raise RuntimeError("yahoo caido")

    monkeypatch.setattr(svc, "_fetch_yahoo_info", fail)
    stats = asyncio.run(service.get(None, "example"))
    assert stats.market_cap is None and stats.volume is None and stats.provider_pe_ratio is None
    assert stats.note


def test_service_propagates_a_positive_trailing_pe(service, monkeypatch):
    monkeypatch.setattr(
        svc, "_fetch_yahoo_info", lambda symbol: {"currency": "USD", "trailingPE": 24.5, "forwardPE": 18.0}
    )
    stats = asyncio.run(service.get(None, "example"))
    assert stats.provider_pe_ratio == 24.5


@pytest.mark.parametrize("raw_currency", [None, "GBp", "ZAc"])
def test_dps_does_not_assume_an_unsourced_major_unit(raw_currency):
    result = _norm(currency=raw_currency, dividendRate=1.2, trailingAnnualDividendYield=0.04)
    assert result["dividend_rate"] is None
    assert result["provider_dividend_yield"] == 0.04


def test_stats_cannot_label_a_yahoo_dps_with_a_different_listing_currency(service, monkeypatch):
    monkeypatch.setattr(svc, "_fetch_yahoo_info", lambda symbol: {
        "currency": "EUR", "dividendRate": 1.2, "trailingAnnualDividendYield": 0.04,
    })
    stats = asyncio.run(service.get(None, "example"))
    assert stats.currency == "USD"
    assert stats.dividend_rate is None
    assert stats.provider_dividend_yield == 0.04


def test_other_listing_currency_drops_currency_figures_and_counts(service, monkeypatch):
    # A15-3: Yahoo en EUR para un listado USD = otro listado (ADR). La
    # capitalización y el BPA se rotularían en USD siendo EUR, y volumen,
    # acciones y beta serían del otro listado: todo None honesto. Los
    # ratios adimensionales del emisor (PER, yield, payout) se conservan.
    monkeypatch.setattr(svc, "_fetch_yahoo_info", lambda symbol: {
        "currency": "EUR", "marketCap": 3.1e12, "trailingEps": 1.9,
        "volume": 52_000_000, "averageVolume": 61_500_000,
        "sharesOutstanding": 15_000_000_000, "beta": 1.25,
        "trailingPE": 24.5, "trailingAnnualDividendYield": 0.04,
        "payoutRatio": 0.15, "dividendRate": 1.2,
    })
    stats = asyncio.run(service.get(None, "example"))
    assert stats.currency == "USD"
    assert stats.market_cap is None and stats.provider_eps_ttm is None
    assert stats.volume is None and stats.avg_volume is None
    assert stats.shares_outstanding is None and stats.beta is None
    assert stats.dividend_rate is None
    assert stats.provider_pe_ratio == 24.5
    assert stats.provider_dividend_yield == 0.04 and stats.provider_payout_ratio == 0.15


def test_pe_kind_declares_trailing_or_forward():
    """A17: el fallback forwardPE viaja declarado; nunca se lee como TTM."""
    assert _norm(trailingPE=24.5, forwardPE=18)["provider_pe_kind"] == "trailing"
    assert _norm(forwardPE=18.25)["provider_pe_kind"] == "forward"
    assert _norm(trailingPE=-3, forwardPE=18)["provider_pe_kind"] is None
    assert _norm()["provider_pe_kind"] is None
