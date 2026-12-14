"""Respaldo por comparables de holdings y financieras: nunca sobre cifras consolidadas.

Antes (main 95a9c193d): BN, sin datos de su motor de holding, caia al respaldo
por multiplos con EV/Ventas 6,3x sobre 75.100 M de ingresos CONSOLIDADOS y
publicaba 71/98/111 $ contra 41,38 $ (bajista 1,7x el precio). Ahora: en un
holding, aseguradora o banco solo valen PER o P/VC; el resto se retiene con su
motivo y los valores que se habrian dado quedan en la traza (no se pierden).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company
from app.services import valuation_service as vs


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with Session(eng) as session:
        session.info["tenant_id"] = 2
        yield session
    eng.dispose()


def _company(db, ticker):
    c = Company(ticker=ticker, name=ticker, exchange="NYSE", currency="USD", sector="S", industry="I",
                company_type="operating", valuation_model="unassigned", special_sources=[], special_risks=[],
                factor_tags=[])
    db.add(c)
    db.commit()
    return c


def _insufficient(engine):
    return {"status": "insufficient_data", "publishable": False, "missing_inputs": ["holding_company_discount"],
            "base_value": None, "expected_value": None, "trace": {"engine": engine, "reason": "SOTP requires ..."}}


def _cross(headline):
    return {"status": "ok", "bear_value": 71.37, "base_value": 98.29, "bull_value": 110.99,
            "expected_value": 95.0, "margin_of_safety": 0.2, "headline_multiple": headline, "peer_median": 6.34}


@pytest.mark.parametrize("engine", ["holding_company", "insurer", "bank"])
@pytest.mark.parametrize("headline", ["ev_to_sales", "ev_to_ebitda", "p_to_fcf"])
def test_holding_y_financieras_no_usan_multiplos_consolidados(monkeypatch, db, engine, headline):
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: _cross(headline))
    out = vs._sector_fallback(db, _company(db, "BN"), object(), _insufficient(engine), to_listing=None,
                              price_currency="USD", reporting_currency="USD")
    assert out["status"] == "insufficient_data"
    assert out["base_value"] is None
    withheld = out["trace"]["sector_engine_fallback_withheld"]
    assert withheld["headline_multiple"] == headline
    assert withheld["indicative_values"]["base_value"] == 98.29  # no se pierde: queda en la traza
    assert "consolidadas" in withheld["reason"]


@pytest.mark.parametrize("headline", ["pe", "pb"])
def test_holding_con_multiplo_atribuible_sigue_dando_respaldo(monkeypatch, db, headline):
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: _cross(headline))
    out = vs._sector_fallback(db, _company(db, "BN"), object(), _insufficient("holding_company"), to_listing=None,
                              price_currency="USD", reporting_currency="USD")
    assert out["status"] == "partial" and out["base_value"] == 98.29



class _Ctx:
    def __init__(self, price):
        self.current_price = price


def test_holding_rescatado_inferido_por_per_con_supuestos_a_la_vista(monkeypatch, db):
    """BN: titular EV/Ventas consolidado, pero la pantalla PER del mismo
    contraste da un valor saneado: se sirve INFERIDO, nunca oficial."""
    cross = _cross("ev_to_sales")
    cross["screens"] = {"pe": {"p25": 38.0, "median": 45.0, "p75": 52.0,
                               "label": "PER", "peer_median_multiple": 12.4, "peer_set_size": 9}}
    cross["provenance"] = {"fact_ids": [1, 2], "periods": ["2026-09-30"]}
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: cross)
    out = vs._sector_fallback(db, _company(db, "BN"), _Ctx(41.38), _insufficient("holding_company"),
                              to_listing=None, price_currency="USD", reporting_currency="USD")
    assert out["status"] == "partial" and out["publishable"] is False
    assert out["base_value"] == 45.0 and out["bear_value"] == 38.0 and out["bull_value"] == 52.0
    assert "inferred_assumptions" in out["publication_blockers"]
    inferred = out["trace"]["inferred_fallback"]
    assert inferred["confidence"] == "baja" and inferred["kind"] == "pe"
    assert inferred["sources"]["fact_ids"] == [1, 2]
    assert any(item["metric"] == "valor_justo_inferido" for item in out["estimated_inputs"])


def test_titular_absurdo_rescatado_por_otra_pantalla_saneada(monkeypatch, db):
    """BABA: mediana de pares del titular 369x (valor >3x el precio); otra
    pantalla saneada se sirve inferida. En un motor consolidado (sotp) solo
    valen PER/P-VC: sin pantalla atribuible saneada se retiene."""
    cross = _cross("pe")
    cross.update({"bear_value": 400.0, "base_value": 600.0, "bull_value": 800.0,
                  "expected_value": 600.0, "margin_of_safety": 0.75, "peer_median": 369.0})
    cross["screens"] = {
        "pe": {"p25": 400.0, "median": 600.0, "p75": 800.0, "label": "PER",
               "peer_median_multiple": 369.0, "peer_set_size": 7},
        "ev_to_ebitda": {"p25": 120.0, "median": 150.0, "p75": 180.0, "label": "EV/EBITDA",
                         "peer_median_multiple": 11.0, "peer_set_size": 7},
    }
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: cross)
    out = vs._sector_fallback(db, _company(db, "BABA"), _Ctx(150.0), _insufficient("sotp"),
                              to_listing=None, price_currency="USD", reporting_currency="USD")
    assert out["status"] == "insufficient_data"
    out = vs._sector_fallback(db, _company(db, "BABA2"), _Ctx(150.0), _insufficient("reit"),
                              to_listing=None, price_currency="USD", reporting_currency="USD")
    assert out["status"] == "partial" and out["base_value"] == 150.0
    assert out["trace"]["inferred_fallback"]["kind"] == "ev_to_ebitda"


def test_sin_pantalla_saneada_no_se_inventa_nada(monkeypatch, db):
    cross = _cross("ev_to_sales")
    cross["screens"] = {"pe": {"p25": 300.0, "median": 400.0, "p75": 500.0,
                               "label": "PER", "peer_median_multiple": 90.0, "peer_set_size": 5}}
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: cross)
    out = vs._sector_fallback(db, _company(db, "BN"), _Ctx(41.38), _insufficient("holding_company"),
                              to_listing=None, price_currency="USD", reporting_currency="USD")
    assert out["status"] == "insufficient_data" and out["base_value"] is None

def test_empresa_operativa_mantiene_ev_ventas(monkeypatch, db):
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: _cross("ev_to_sales"))
    out = vs._sector_fallback(db, _company(db, "XYZ"), object(), _insufficient("reit"), to_listing=None,
                              price_currency="USD", reporting_currency="USD")
    assert out["status"] == "partial"


def _cross_con_pantalla(median, price_screen="ev_to_sales"):
    cross = _cross(price_screen)
    cross["screens"] = {price_screen: {"p25": median * 0.8, "median": median, "p75": median * 1.2,
                                       "label": "EV/Ventas", "peer_median_multiple": 4.2,
                                       "peer_set_size": 8}}
    cross["provenance"] = {"fact_ids": [3], "periods": ["2026-09-30"]}
    return cross


@pytest.mark.parametrize("engine", ["pre_revenue", "standard_dcf"])
def test_sin_cifra_respaldo_inferido_etiquetado(monkeypatch, db, engine):
    """ASTS/RKLB/ONDS/KRKNF (quema/pre-ingresos) y CHTR/HIMS (DCF sin
    inputs): pantalla saneada en banda = valor INFERIDO orientativo con
    supuestos a la vista, nunca «No evaluable» mudo ni cifra oficial."""
    monkeypatch.setattr(vs, "_relative_multiples_cross_check",
                        lambda *a, **k: _cross_con_pantalla(55.0))
    insufficient = _insufficient(engine)
    insufficient["status"] = "quema_de_caja" if engine == "pre_revenue" else "insufficient_data"
    out = vs._inferred_only_fallback(
        db, _company(db, "ASTS"), _Ctx(50.0), insufficient, engine=engine,
        to_listing=None, price_currency="USD", reporting_currency="USD",
        listing_price=50.0)
    assert out["status"] == "partial" and out["publishable"] is False
    assert out["base_value"] == 55.0
    assert "inferred_assumptions" in out["publication_blockers"]
    assert out["trace"]["inferred_fallback"]["confidence"] == "baja"
    assert any(item["metric"] == "valor_justo_inferido" for item in out["estimated_inputs"])


@pytest.mark.parametrize("median", [3.05, 400.0])
def test_sin_pantalla_en_banda_no_se_inventa_pre_revenue(monkeypatch, db, median):
    """ASTS a 3,05 frente a 40,97 (0,07x) o una pantalla a 8x: fuera de
    banda no hay cifra inventada; se sirve el N/D original con su motivo."""
    monkeypatch.setattr(vs, "_relative_multiples_cross_check",
                        lambda *a, **k: _cross_con_pantalla(median))
    insufficient = _insufficient("pre_revenue")
    out = vs._inferred_only_fallback(
        db, _company(db, "RKLB"), _Ctx(40.97), insufficient, engine="pre_revenue",
        to_listing=None, price_currency="USD", reporting_currency="USD",
        listing_price=40.97)
    assert out is insufficient


def test_partial_sin_cifra_necesita_respaldo_inferido():
    """NVDA (14-dic-2026): DCF ``partial`` con esperado N/D explicado y
    sin cifra positiva = respaldo inferido; un ``partial`` CON cifra
    orientativa no se sustituye, y un motor ajeno tampoco entra."""
    partial_nd = {"status": "partial", "publishable": False,
                  "expected_value": None, "base_value": None}
    assert vs._needs_inferred_fallback(partial_nd, "standard_dcf") is True
    assert vs._needs_inferred_fallback(partial_nd, "scenario") is True
    con_cifra = {**partial_nd, "expected_value": 120.0}
    assert vs._needs_inferred_fallback(con_cifra, "standard_dcf") is False
    assert vs._needs_inferred_fallback(partial_nd, "bank") is False
    ok = {"status": "ok", "publishable": True, "expected_value": 120.0}
    assert vs._needs_inferred_fallback(ok, "standard_dcf") is False


def test_partial_nvda_rescatado_inferido_con_motivo(monkeypatch, db):
    """El respaldo del partial N/D lleva el motivo exacto (nota del
    esperado + bloqueos) en supuestos y aviso, nunca una cifra oficial."""
    monkeypatch.setattr(vs, "_relative_multiples_cross_check",
                        lambda *a, **k: _cross_con_pantalla(170.0, "pe"))
    partial = {
        "status": "partial", "publishable": False, "missing_inputs": [],
        "bear_value": None, "base_value": None, "bull_value": 210.0,
        "expected_value": None,
        "publication_blockers": ["traceable_wacc"],
        "scenario_notes": {"expected": "Valor esperado N/D: falta un escenario con FCF terminal positivo."},
        "trace": {"engine": "standard_dcf"},
    }
    out = vs._inferred_only_fallback(
        db, _company(db, "NVDA"), _Ctx(180.0), partial, engine="standard_dcf",
        to_listing=None, price_currency="USD", reporting_currency="USD",
        listing_price=180.0)
    assert out["status"] == "partial" and out["publishable"] is False
    assert out["base_value"] == 170.0 and out["expected_value"] == 170.0
    assert "inferred_assumptions" in out["publication_blockers"]
    supuestos = " ".join(out["trace"]["inferred_fallback"]["assumptions"])
    assert "FCF terminal positivo" in supuestos and "traceable_wacc" in supuestos
    assert "INFERIDO" in out["trace"]["notice"]
    assert any(item["metric"] == "valor_justo_inferido" for item in out["estimated_inputs"])


def test_respaldo_usa_precio_de_listado_no_de_reporte(monkeypatch, db):
    """BABA: pantallas escaladas a la divisa de listado (USD); el precio
    del contexto va en divisa de reporte (CNY). Comparar contra el de
    reporte rechazaba/aceptaba pantallas con error ~7x."""
    cross = _cross("pe")
    cross.update({"bear_value": 400.0, "base_value": 600.0, "bull_value": 800.0,
                  "expected_value": 600.0, "margin_of_safety": 0.75, "peer_median": 369.0})
    cross["screens"] = {"pb": {"p25": 120.0, "median": 150.0, "p75": 180.0, "label": "P/VC",
                               "peer_median_multiple": 2.1, "peer_set_size": 7}}
    monkeypatch.setattr(vs, "_relative_multiples_cross_check", lambda *a, **k: cross)
    out = vs._sector_fallback(db, _company(db, "BABA"), _Ctx(1050.0), _insufficient("reit"),
                              to_listing=0.14, price_currency="USD", reporting_currency="CNY",
                              listing_price=150.0)
    assert out["status"] == "partial" and out["base_value"] == 150.0
    assert out["margin_of_safety"] == 0.0
