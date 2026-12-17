"""Cosecha fiscal de fin de año (``tax_harvest_service``): huecos de mutación.

Casos que dejan vivos los mutantes: lotes FIFO construidos a mano (varias
compras a precios distintos, ventas previas que consumen lotes), la ventana
de los dos meses calculada con los lotes que quedan TRAS la venta FIFO (no
con la posición actual), FX viejo o ausente (SIN_DATOS, nunca un tipo de
otra semana), el ahorro como banda (nunca una cifra exacta) y la puerta de
temporada (nov-dic o bajo demanda).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    FXRate,
    MarketPrice,
    Portfolio,
    Position,
    Transaction,
)
from app.services.sale_simulation import simulate_fifo_sale
from app.services.tax_harvest_service import TaxHarvestService

TODAY = date(2026, 11, 20)  # en temporada (noviembre)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        for ticker, currency in (
            ("EURCO", "EUR"), ("GAINCO", "EUR"), ("BLOCKCO", "EUR"),
            ("USDCO", "USD"), ("NOPRICE", "EUR"), ("LOSSY", "EUR"),
            ("MIXCO", "EUR"),
        ):
            session.add(Company(ticker=ticker, name=ticker, exchange="XETA",
                                currency=currency, company_type="holding",
                                valuation_model="unassigned"))
        session.add(Portfolio(tenant_id=1, name="P", base_currency="EUR", is_default=True))
        session.commit()
        yield session
    engine.dispose()


def _company(db, ticker):
    return db.query(Company).filter_by(ticker=ticker).one()


def _tx(db, ticker, day, action, qty, price, *, currency=None, fees="0"):
    company = _company(db, ticker)
    db.add(Transaction(tenant_id=1, company_id=company.id, trade_date=date.fromisoformat(day),
                       action=action, quantity=D(qty), price=D(price), fees=D(fees),
                       currency=currency or company.currency))
    db.commit()


def _rate(db, day, rate, quote="USD"):
    db.add(FXRate(base_currency="EUR", quote_currency=quote,
                  rate_date=date.fromisoformat(day), rate=D(rate), source="ECB"))
    db.commit()


def _quote(db, ticker, day, close, *, currency=None):
    company = _company(db, ticker)
    db.add(MarketPrice(company_id=company.id, date=date.fromisoformat(day),
                       close=D(close), source="test",
                       quote_currency=currency or company.currency))
    db.commit()


def _pos(db, ticker, qty, *, price="0", as_of="2026-11-20", currency=None):
    company = _company(db, ticker)
    db.add(Position(tenant_id=1, company_id=company.id, quantity=D(qty),
                    currency=currency or company.currency, market_price=D(price),
                    as_of=date.fromisoformat(as_of)))
    db.commit()


def _scan(db, **kwargs):
    kwargs.setdefault("today", TODAY)
    return TaxHarvestService().scan(db, fiscal_year=2026, **kwargs)


def _candidate(result, ticker):
    return next(c for c in result["candidates"] if c["ticker"] == ticker)


def test_fifo_multi_lot_prior_sale_consumes_oldest_and_latent_loss_is_exact(db):
    # 10 @ 200 + 10 @ 100; venta previa de 5 @ 180 consume el lote viejo:
    # quedan 5 @ 200 + 10 @ 100 = coste 2.000. A 90 €: 15 x 90 = 1.350.
    _tx(db, "EURCO", "2026-01-10", "buy", "10", "200")
    _tx(db, "EURCO", "2026-02-10", "buy", "10", "100")
    _tx(db, "EURCO", "2026-06-01", "sell", "5", "180")
    _pos(db, "EURCO", "15")
    _quote(db, "EURCO", "2026-11-19", "90")
    # Ganancia realizada del año para compensar: 10 @ 100 -> 10 @ 150.
    _tx(db, "GAINCO", "2026-01-10", "buy", "10", "100")
    _tx(db, "GAINCO", "2026-03-01", "sell", "10", "150")

    result = _scan(db)

    assert result["available"] is True
    assert result["label"] == "BORRADOR"
    assert "Borrador, no asesoramiento fiscal" in result["disclaimer"]
    candidate = _candidate(result, "EURCO")
    assert candidate["cost_eur"] == 2000.0
    assert candidate["proceeds_eur"] == 1350.0
    assert candidate["latent_loss_eur"] == 650.0
    assert candidate["computable_loss_eur"] == 650.0
    assert candidate["blocked_quantity"] == 0
    assert candidate["repurchase_deadline"] == "2027-01-20"
    assert candidate["price_source"] == "cotizacion"
    # Realizada neta: -100 (EURCO) + 500 (GAINCO) = 400 compensables.
    assert result["realized"]["net_gyp_base"] == 400.0
    assert result["realized"]["compensable_gains_base"] == 400.0
    assert result["total_computable_loss_eur"] == 650.0
    assert result["offset_gains_eur"] == 400.0
    # El ahorro es una BANDA (19 % - 30 % de la escala del ahorro 2025/2026),
    # nunca una cifra exacta: sin clave de ahorro exacto en la respuesta.
    assert "ahorro_estimado_eur" not in result
    band = result["saving_band_eur"]
    assert band["min_eur"] == 76.0
    assert band["max_eur"] == 120.0
    assert band["label"].startswith("Hasta ~120")
    assert "banda estimada" in band["label"]


def test_recent_buy_does_not_block_a_full_sale_but_partial_sale_is_blocked(db):
    # Compra 3 semanas antes de la venta: con la posición ACTUAL parecería
    # recompra; con los lotes que quedan TRAS venderlo todo (ninguno) no
    # bloquea nada. La ventana se calcula sobre el remanente FIFO.
    _tx(db, "BLOCKCO", "2026-01-10", "buy", "10", "100")
    _tx(db, "BLOCKCO", "2026-11-02", "buy", "10", "90")
    _pos(db, "BLOCKCO", "20")
    _quote(db, "BLOCKCO", "2026-11-19", "80")

    result = _scan(db)
    candidate = _candidate(result, "BLOCKCO")
    assert candidate["latent_loss_eur"] == 300.0
    assert candidate["blocked_quantity"] == 0
    assert candidate["computable_loss_eur"] == 300.0

    # El mismo libro con venta PARCIAL sí bloquea: quedan 10 @ 90 compradas
    # dentro de la ventana de 2 meses, que absorben la pérdida entera.
    partial = simulate_fifo_sale(db, tenant_id=1, company_id=_company(db, "BLOCKCO").id,
                                 quantity=D("10"), held_quantity=D("20"), sale_date=TODAY)
    assert partial is not None
    assert partial.blocking_qty == D("10")
    assert partial.blocking_dates == [date(2026, 11, 2)]


def test_missing_purchase_fx_does_not_block_dgt_cost_but_missing_sale_fx_does(db):
    # Criterio DGT V0152-26: el coste en euros sale del coste nativo al cambio
    # de la VENTA. Sin tipo cerca de la compra el coste sigue siendo conocido
    # (100 $ x 0,95 = 95 €); sin tipo cerca de la venta, no hay nada que
    # convertir y la posición va a sin_datos.
    _rate(db, "2026-11-19", "0.95")
    _tx(db, "USDCO", "2026-05-05", "buy", "10", "10")
    _pos(db, "USDCO", "10")
    _quote(db, "USDCO", "2026-11-19", "8", currency="USD")

    result = _scan(db)
    candidate = _candidate(result, "USDCO")
    assert candidate["proceeds_eur"] == 76.0
    assert candidate["cost_eur"] == 95.0
    assert candidate["computable_loss_eur"] == 19.0


def test_lot_currency_differs_from_sale_currency_and_no_purchase_fx_is_sin_datos(db):
    # Lotes en USD, venta en EUR (listado en EUR): el coste DGT no aplica y
    # el coste al cambio de compra no se conoce -> sin_datos, nunca un 0.
    _tx(db, "MIXCO", "2026-05-05", "buy", "10", "10", currency="USD")
    _pos(db, "MIXCO", "10")
    _quote(db, "MIXCO", "2026-11-19", "8", currency="EUR")

    result = _scan(db)
    assert result["candidates"] == []
    (item,) = result["sin_datos"]
    assert item["ticker"] == "MIXCO"
    assert item["reason"] == (
        "Sin tipo de cambio reciente para algún lote: el coste en euros no se conoce."
    )


def test_position_without_any_price_is_sin_datos(db):
    _pos(db, "NOPRICE", "5")

    result = _scan(db)
    assert result["candidates"] == []
    (item,) = result["sin_datos"]
    assert item["ticker"] == "NOPRICE"
    assert item["reason"] == "Sin cotización ni precio guardado para valorar la posición."


def test_stale_fx_rate_for_the_sale_is_sin_datos_too(db):
    # Tipo cerca de la compra (2026-05-01) pero el último antes de hoy es de
    # mayo: a 7 días de la venta no vale, aunque exista.
    _rate(db, "2026-05-01", "0.90")
    _tx(db, "USDCO", "2026-05-05", "buy", "10", "10")
    _pos(db, "USDCO", "10")
    _quote(db, "USDCO", "2026-11-19", "8", currency="USD")

    result = _scan(db)
    assert result["candidates"] == []
    (item,) = result["sin_datos"]
    assert item["ticker"] == "USDCO"
    assert item["reason"] == (
        "Sin tipo de cambio reciente para convertir el importe de la venta a euros."
    )


def test_out_of_season_needs_force(db):
    june = date(2026, 6, 15)
    result = TaxHarvestService().scan(db, fiscal_year=2026, today=june)
    assert result["available"] is False
    assert result["reason"] == "fuera_de_temporada"
    assert result["next_season"] == "2026-11-01"
    assert "Borrador, no asesoramiento fiscal" in result["disclaimer"]

    forced = TaxHarvestService().scan(db, fiscal_year=2026, force=True, today=june)
    assert forced["available"] is True
    assert forced["forced"] is True
    assert forced["in_season"] is False


def test_wrong_fiscal_year_is_a_value_error(db):
    with pytest.raises(ValueError, match="ejercicio en curso"):
        TaxHarvestService().scan(db, fiscal_year=2025, today=TODAY)


def test_non_eur_base_currency_has_candidates_but_no_fiscal_scenario(db):
    db.query(Portfolio).one().base_currency = "USD"
    db.commit()
    _tx(db, "EURCO", "2026-01-10", "buy", "10", "200")
    _pos(db, "EURCO", "10")
    _quote(db, "EURCO", "2026-11-19", "90")

    result = _scan(db)
    assert _candidate(result, "EURCO")["computable_loss_eur"] == 1100.0
    assert result["fiscal_available"] is False
    assert result["fiscal_unavailable_reason"] is not None
    assert "divisa base no es EUR" in result["fiscal_unavailable_reason"]
    assert result["offset_gains_eur"] is None
    assert result["saving_band_eur"] is None


def test_prior_year_losses_reduce_compensable_gains(db):
    # 2025: pérdida neta de 500. 2026: ganancia de 500. El arrastre
    # (art. 49.1.b, 4 años) ya compensa la ganancia: no queda nada que
    # compensar con la cosecha, aunque haya minusvalía latente.
    _tx(db, "LOSSY", "2025-01-10", "buy", "10", "100")
    _tx(db, "LOSSY", "2025-06-01", "sell", "10", "50")
    _tx(db, "GAINCO", "2026-01-10", "buy", "10", "100")
    _tx(db, "GAINCO", "2026-03-01", "sell", "10", "150")
    _tx(db, "EURCO", "2026-01-10", "buy", "10", "200")
    _pos(db, "EURCO", "10")
    _quote(db, "EURCO", "2026-11-19", "90")

    result = _scan(db)
    assert result["realized"]["net_gyp_base"] == 500.0
    assert result["realized"]["prior_losses_applied_base"] == 500.0
    assert result["realized"]["loss_compensation_estimativo"] is True
    assert result["realized"]["compensable_gains_base"] == 0.0
    assert result["offset_gains_eur"] == 0.0
    assert result["saving_band_eur"]["max_eur"] == 0.0
    # La minusvalía sigue listada: podrá arrastrarse, pero este año no ahorra.
    assert _candidate(result, "EURCO")["computable_loss_eur"] == 1100.0


def test_no_realized_gains_lists_candidates_with_zero_saving(db):
    _tx(db, "EURCO", "2026-01-10", "buy", "10", "200")
    _pos(db, "EURCO", "10")
    _quote(db, "EURCO", "2026-11-19", "90")

    result = _scan(db)
    assert result["realized"]["net_gyp_base"] == 0.0
    assert result["realized"]["compensable_gains_base"] == 0.0
    assert result["offset_gains_eur"] == 0.0
    assert result["saving_band_eur"]["max_eur"] == 0.0
    assert _candidate(result, "EURCO")["computable_loss_eur"] == 1100.0


def test_saved_price_is_used_when_there_is_no_quote_and_hold_blocks_it(db):
    _tx(db, "EURCO", "2026-01-10", "buy", "10", "200")
    _pos(db, "EURCO", "10", price="90", as_of="2026-11-18")
    result = _scan(db)
    candidate = _candidate(result, "EURCO")
    assert candidate["price_source"] == "precio_guardado"
    assert candidate["price_date"] == "2026-11-18"
    assert candidate["computable_loss_eur"] == 1100.0

    # Valoración en suspenso: el precio guardado no es una cotización.
    db.query(Position).one().valuation_hold_reason = "split sin verificar"
    db.commit()
    held = _scan(db)
    assert held["candidates"] == []
    assert held["sin_datos"][0]["reason"] == (
        "Valoración en suspenso: el precio guardado no es una cotización."
    )


def test_gain_positions_are_listed_apart_not_as_candidates(db):
    _tx(db, "EURCO", "2026-01-10", "buy", "10", "100")
    _pos(db, "EURCO", "10")
    _quote(db, "EURCO", "2026-11-19", "150")

    result = _scan(db)
    assert result["candidates"] == []
    assert result["sin_perdida_latente"] == [{"ticker": "EURCO", "latent_gain_eur": 500.0}]


def test_harvest_does_not_offer_a_two_month_deadline_for_uncovered_venues(db):
    for ticker, venue in (("EURCO", "OTC"), ("LOSSY", "XETRA")):
        _company(db, ticker).exchange = venue
        db.commit()
        _tx(db, ticker, "2026-01-05", "buy", "100", "10")
        _quote(db, ticker, "2026-11-20", "8")
        _pos(db, ticker, "100")
    result = _scan(db)
    assert not result["candidates"]
    assert {r["ticker"]: r["wash_sale_rule"] for r in result["repurchase_cases_excluded"]} == {
        "EURCO": "es-irpf-1y", "LOSSY": None,
    }
