"""Valor justo único entre superficies y guarda general de porcentajes.

Regresiones (auditoría 15-dic-2026):
- UBER: 188 / 160 / N/D según pantalla. La lectura persistida publicable
  y vigente (la del lote cartera/watchlist/screener) manda también en el
  single-ticker (ficha/Inicio): no hay recálculo en vivo rival.
- ASTS: -1.546 % de margen. Causa raíz: (V-P)/V con V positivo diminuto
  frente a P (denominador casi cero). Guarda general 0,2x-5x para toda
  empresa: fuera de banda, no calculable con motivo en llano.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ValuationModel, ValuationOutput
from app.services import fair_value_service as fvs
from app.valuation.margin_convention import (
    REASON_NON_POSITIVE_PRICE,
    REASON_NON_POSITIVE_VALUE,
    REASON_RATIO_OUT_OF_BAND,
    guarded_margin_of_safety,
    guarded_stored_margin,
    guarded_stored_upside,
    guarded_upside,
    percent_sanity_reason_es,
)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    yield session
    session.close()


def _company(db, ticker, currency="USD", exchange="NYSE"):
    company = Company(ticker=ticker, name=ticker, exchange=exchange, currency=currency,
                      company_type="listed", valuation_model="dcf")
    db.add(company)
    db.flush()
    return company


def _engine_output(db, company, *, status, expected, currency="USD"):
    model = ValuationModel(company_id=company.id, model_type="dcf", version=1,
                           status=status, calculation_trace={})
    db.add(model)
    db.flush()
    db.add(ValuationOutput(
        valuation_model_id=model.id, scenario="base", value_per_share=expected,
        output_payload={"expected_value": expected, "base_value": expected,
                        "value_currency": currency,
                        "value_per_share_basis": "ordinary_share"},
    ))
    db.flush()


# (perfil, valor justo, precio): la guarda es general, sin tickers a mano.
@pytest.mark.parametrize(
    "perfil,value,price",
    [
        ("plataforma", 188.0, 95.0),        # V/P ~1,98: publicable
        ("pre_revenue", 3.0, 50.0),         # V/P 0,06: el -1.546 % de ASTS
        ("madura", 160.0, 95.0),            # V/P ~1,68: publicable
        ("europea", 42.0, 38.0),            # EUR, V/P ~1,11: publicable
        ("europea_extrema", 400.0, 38.0),   # V/P >5: no publicable
    ],
)
def test_guarda_general_por_perfil(perfil, value, price):
    margin, margin_reason = guarded_margin_of_safety(value, price)
    upside, upside_reason = guarded_upside(value, price)
    ratio = value / price
    if 0.2 <= ratio <= 5.0:
        assert margin == pytest.approx((value - price) / value)
        assert upside == pytest.approx((value - price) / price)
        assert margin_reason is None and upside_reason is None
    else:
        assert margin is None and upside is None
        assert margin_reason == REASON_RATIO_OUT_OF_BAND
        assert upside_reason == REASON_RATIO_OUT_OF_BAND
        # Motivo en llano, nunca la cifra absurda.
        assert "muy lejos del precio" in percent_sanity_reason_es(margin_reason)


@pytest.mark.parametrize(
    "value,price,reason",
    [
        (-12.0, 50.0, REASON_NON_POSITIVE_VALUE),   # potencial < -100 % imposible
        (0.0, 50.0, REASON_NON_POSITIVE_VALUE),     # denominador cero
        (10.0, 0.0, REASON_NON_POSITIVE_PRICE),
        (10.0, -3.0, REASON_NON_POSITIVE_PRICE),
        (None, 50.0, "not_finite"),
        (float("nan"), 50.0, "not_finite"),
        (float("inf"), 50.0, "not_finite"),
    ],
)
def test_guarda_denominadores(value, price, reason):
    assert guarded_margin_of_safety(value, price) == (None, reason)
    assert guarded_upside(value, price) == (None, reason)


def test_margen_archivado_absurdo_no_se_publica():
    # ASTS: -15,46 archivado no sale como -1.546 % en ninguna superficie.
    assert guarded_stored_margin(-15.46) == (None, REASON_RATIO_OUT_OF_BAND)
    assert guarded_stored_margin(0.96) == (None, REASON_RATIO_OUT_OF_BAND)
    assert guarded_stored_margin(-0.25) == (-0.25, None)
    assert guarded_stored_margin(-4.0) == (-4.0, None)   # borde 0,2x
    assert guarded_stored_margin(0.8) == (0.8, None)     # borde 5x
    assert guarded_stored_upside(-15.46) == (None, REASON_RATIO_OUT_OF_BAND)
    assert guarded_stored_upside(1.67) == (1.67, None)


def test_single_y_lote_misma_cifra_persistida_publicable(db, monkeypatch):
    """UBER: con motor final persistido (160), ficha/Inicio no recalculan 188."""
    company = _company(db, "PLAT")
    _engine_output(db, company, status="final", expected=160.0)
    db.commit()
    calls = []

    class FakeValuation:
        def value_company(self, _db, _company):
            calls.append(_company.ticker)
            return {"expected_value": 188.0, "publishable": True,
                    "value_currency": "USD", "value_per_share_basis": "ordinary_share"}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", FakeValuation)
    single = fvs.resolve_fair_value(db, company, live=True)
    batch = fvs.resolve_fair_values(db, [company])[company.id]
    assert calls == []  # sin recálculo rival
    assert single["value"] == batch["value"] == 160.0
    assert single["source"] == batch["source"] == "motor"
    assert single["label"] == batch["label"]
    assert single["as_of"] == batch["as_of"]


def test_lote_live_missing_mejora_orientativo_sin_crear_rival(db, monkeypatch):
    """Cartera: orientativo persistido + live publicable = misma cifra que ficha."""
    company = _company(db, "PREV")
    _engine_output(db, company, status="draft", expected=42.0)
    db.commit()

    class FakeValuation:
        def value_company(self, _db, _company):
            return {"expected_value": 55.0, "publishable": True,
                    "value_currency": "USD", "value_per_share_basis": "ordinary_share"}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", FakeValuation)
    plain = fvs.resolve_fair_values(db, [company])[company.id]
    assert plain["value"] == 42.0 and plain["publishable"] is False
    derived = fvs.resolve_fair_values(db, [company], live_missing_limit=1)[company.id]
    assert derived["value"] == 55.0 and derived["publishable"] is True


def test_lote_live_missing_orientativo_sustituye_orientativo_persistido(db, monkeypatch):
    """Orientativo persistido + orientativo en vivo: Cartera = ficha.

    La lectura en vivo ya aplica la precedencia canónica; retener el
    orientativo guardado porque el nuevo tampoco es publicable dejaba
    dos cifras «orientativas» distintas según la pantalla. General:
    cualquier perfil sin tesis y con motor no publicable."""
    company = _company(db, "ORIENT")
    _engine_output(db, company, status="draft", expected=42.0)
    db.commit()

    class FakeValuation:
        def value_company(self, _db, _company):
            return {"expected_value": 50.0, "publishable": False,
                    "value_currency": "USD", "value_per_share_basis": "ordinary_share"}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", FakeValuation)
    single = fvs.resolve_fair_value(db, company, live=True)
    derived = fvs.resolve_fair_values(db, [company], live_missing_limit=1)[company.id]
    assert single["value"] == derived["value"] == 50.0
    assert derived["publishable"] is False
    assert derived["source"] == single["source"] == "motor_orientativo"


def test_lote_live_missing_ausencia_usa_motivo_en_vivo(db, monkeypatch):
    """Sin cifra en ninguna corrida: el motivo es el de hoy, no el guardado."""
    company = _company(db, "HUECO")
    db.commit()

    class FakeValuation:
        def value_company(self, _db, _company):
            return {"status": "insufficient_data", "reason": "Faltan estados financieros recientes.",
                    "missing_inputs": ["financial_statements"]}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", FakeValuation)
    single = fvs.resolve_fair_value(db, company, live=True)
    derived = fvs.resolve_fair_values(db, [company], live_missing_limit=1)[company.id]
    assert derived["value"] is None and single["value"] is None
    assert derived["reason"] == single["reason"]
    assert "Faltan estados financieros" in derived["reason"]


def test_lote_live_missing_sin_cifra_conserva_orientativo_persistido(db, monkeypatch):
    """Recálculo sin cifra + orientativo guardado: no se borra la cifra.

    Mismo fallback que el single-ticker: la ausencia en vivo no esconde
    la lectura persistida que el resto de superficies sigue sirviendo."""
    company = _company(db, "GUARDA")
    _engine_output(db, company, status="draft", expected=42.0)
    db.commit()

    class FakeValuation:
        def value_company(self, _db, _company):
            return {"status": "insufficient_data", "reason": "Faltan datos de hoy.",
                    "missing_inputs": ["financial_statements"]}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", FakeValuation)
    derived = fvs.resolve_fair_values(db, [company], live_missing_limit=1)[company.id]
    assert derived["value"] == 42.0 and derived["publishable"] is False


def test_sin_canonico_mismo_estado_honesto(db):
    company = _company(db, "EURO", currency="EUR", exchange="BME")
    db.commit()
    single = fvs.resolve_fair_value(db, company, live=False)
    batch = fvs.resolve_fair_values(db, [company])[company.id]
    assert single["value"] is None and batch["value"] is None
    assert single["label"] == batch["label"] == "Sin valor justo"
    assert single["reason"] == batch["reason"]
