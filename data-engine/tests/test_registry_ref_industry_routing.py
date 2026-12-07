"""Routing por industria de la referencia (financedatabase) para research_candidate.

Decision 7-dic-2026 (medido en prod: 47 research_candidate con industry
«Unknown» caían en el DCF de caja; 29 tienen referencia que sí distingue).
Prestamistas (Banks, Consumer Lending, Mortgage Finance, Mortgage REITs) van
al motor bank —un REIT hipotecario es un prestamista, nunca un DCF de caja—;
Insurance al insurer (brokers excluidos); Capital Markets sigue el precedente
KKR/BN/CGEO.L (holding). «Payments & Specialty Finance» no tiene regla global
(movería a V/MA): HASI va por ticker. Marco y motor coinciden.
"""

from __future__ import annotations

import pytest

from app.services.company_framework import resolve_company_framework
from app.valuation.engines.registry import resolve_engine_key
from tests.test_company_framework_reit_referencia import _company, _db, _ref


@pytest.mark.parametrize(
    "ref_industry",
    ["Banks", "Consumer Lending", "Mortgage Finance", "Mortgage REITs"],
)
def test_prestamistas_por_referencia_van_a_bank(ref_industry):
    db = _db()
    company = _company(db, "ZZBK", industry="Unknown")
    _ref(db, "ZZBK", ref_industry)
    assert resolve_engine_key(company) == "bank"
    assert resolve_company_framework(company).key == "bank"


def test_aseguradora_por_referencia_va_a_insurer():
    db = _db()
    company = _company(db, "ZZIN", industry="Unknown")
    _ref(db, "ZZIN", "Insurance")
    assert resolve_engine_key(company) == "insurer"
    assert resolve_company_framework(company).key == "insurer"


def test_broker_de_seguros_por_referencia_no_es_insurer():
    db = _db()
    company = _company(db, "ZZBR", industry="Unknown")
    _ref(db, "ZZBR", "Insurance Brokers")
    assert resolve_engine_key(company) == "standard_dcf"


def test_capital_markets_sin_clasificar_va_a_motor_nd():
    """La ref no distingue gestora de broker (APO y JEF llevan la misma
    etiqueta): N/D declarado en el punto común de resolución (decisión
    7-dic-2026, un modelo dudoso es peor que un N/D), en TODAS las rutas
    (barrido, enqueue directo, watchlist manual, worker), no standard_dcf.
    El marco generic_fcf queda inerte: el motor N/D bloquea la tesis antes."""
    db = _db()
    company = _company(db, "ZZCM", industry="Unknown")
    _ref(db, "ZZCM", "Capital Markets")
    assert resolve_engine_key(company) == "nd_capital_markets"


def test_capital_markets_nd_es_nd_con_motivo_en_value_company():
    """Ruta worker/watchlist/enqueue: value_company publica N/D con motivo,
    nunca un DCF (caso JEF medido en prod, 7-dic-2026)."""
    from app.services.valuation_service import ValuationService

    db = _db()
    company = _company(db, "ZZCM", industry="Unknown")
    _ref(db, "ZZCM", "Capital Markets")
    db.commit()
    result = ValuationService().value_company(db, company)
    assert result["status"] == "insufficient_data"
    assert result.get("base_value") is None
    assert (result.get("trace") or {}).get("engine") == "nd_capital_markets"
    assert "Mercados de capital sin clasificar" in str((result.get("trace") or {}).get("reason"))
    assert "capital_markets_classification" in ((result.get("trace") or {}).get("missing_inputs") or [])


def test_capital_markets_nd_no_lo_reemplaza_modelo_declarado():
    """Un valuation_model declarado «dcf» no reabre el DCF: la clasificación
    manda (veracidad)."""
    db = _db()
    company = _company(db, "ZZCM", industry="Unknown")
    _ref(db, "ZZCM", "Capital Markets")
    company.valuation_model = "dcf"
    assert resolve_engine_key(company) == "nd_capital_markets"


def test_capital_markets_nd_respeta_pending_general_rule():
    """Los tickers con motor propio se salvan del N/D (precedente)."""
    db = _db()
    company = _company(db, "KKR", industry="Unknown")
    _ref(db, "KKR", "Capital Markets")
    assert resolve_engine_key(company) == "holding_company"
    db2 = _db()
    company2 = _company(db2, "HASI", industry="Unknown")
    _ref(db2, "HASI", "Capital Markets")
    assert resolve_engine_key(company2) == "bank"


def test_kkr_mantiene_holding_por_ticker_precedente():
    db = _db()
    company = _company(db, "KKR", industry="Unknown")
    _ref(db, "KKR", "Capital Markets")
    assert resolve_engine_key(company) == "holding_company"


def test_reit_hipotecario_por_industria_propia_va_a_bank():
    db = _db()
    company = _company(db, "ZZMR", industry="REIT - Mortgage")
    assert resolve_engine_key(company) == "bank"
    assert resolve_company_framework(company).key == "bank"


def test_payments_specialty_finance_no_tiene_regla_global():
    # V/MA comparten esta ref: una regla global los movería. Sin regla.
    db = _db()
    company = _company(db, "ZZPS", industry="Unknown")
    _ref(db, "ZZPS", "Payments & Specialty Finance")
    assert resolve_engine_key(company) == "standard_dcf"


def test_hasi_va_por_ticker_como_kkr():
    db = _db()
    company = _company(db, "HASI", industry="Unknown")
    _ref(db, "HASI", "Payments & Specialty Finance")
    assert resolve_engine_key(company) == "bank"


def test_guard_de_divisa_protege_otra_bolsa():
    # Mismo símbolo en otra bolsa (ref USD, ficha EUR, caso HOME): no aplica.
    db = _db()
    company = _company(db, "ZZEU", industry="Unknown", currency="EUR")
    _ref(db, "ZZEU", "Banks", currency="USD")
    assert resolve_engine_key(company) == "standard_dcf"


def test_developer_sin_senal_sigue_en_dcf_generico():
    db = _db()
    company = _company(db, "ZZDV", industry="Unknown")
    _ref(db, "ZZDV", "Real Estate Development & Services")
    assert resolve_engine_key(company) == "standard_dcf"
    assert resolve_company_framework(company).key == "generic_fcf"


def test_preferente_nombra_a_la_ordinaria():
    from app.services.tracked_analysis import non_thesis_instrument_reason

    reason = non_thesis_instrument_reason("AHL-PD", "AHL-PD", {"AHL"}.__contains__)
    assert reason == "preferente de AHL: la tesis la lleva la ordinaria"


def test_preferente_sin_ordinaria_se_excluye_con_motivo():
    from app.services.tracked_analysis import non_thesis_instrument_reason

    reason = non_thesis_instrument_reason("ANG-PA", "ANG-PA", {"OTRA"}.__contains__)
    assert reason == "instrumento preferente sin ordinaria en el universo"


def test_fondos_y_etfs_por_nombre_no_trust():
    from app.services.tracked_analysis import non_thesis_instrument_reason

    no = {"AHL"}.__contains__
    assert non_thesis_instrument_reason("FXA", "INVESCO CURRENCYSHARES AUSTR", no) is not None
    assert non_thesis_instrument_reason("USO", "UNITED STATES OIL FUND LP", no) is not None
    # «Trust» a secas NO marca: MSB (Mesabi Trust) es una empresa real.
    assert non_thesis_instrument_reason("MSB", "Mesabi Trust", no) is None
    # Una empresa ordinaria no se excluye nunca por esta regla.
    assert non_thesis_instrument_reason("SAN", "Banco Santander SA", no) is None


def test_sweep_excluye_instrumentos_con_motivo_visible(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models import Tenant
    from app.models.entities import Base
    from app.services import tracked_analysis as tracked
    from tests.test_tracked_analysis import _company, _watch

    monkeypatch.setenv("THESIS_UNIVERSE_SWEEP_TENANTS", "all")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="t1"))
        db.commit()
        db.info.update(tenant_id=1, user_id="u1")
        _company(db, "AHL")
        _company(db, "AHL-PD")
        uso = _company(db, "USO")
        uso.name = "UNITED STATES OIL FUND LP"
        msb = _company(db, "MSB")
        msb.name = "Mesabi Trust"
        db.commit()
        _watch(db, "AHL")
        calls = []

        def enqueue(db, ticker, **kwargs):
            calls.append(ticker)
            return object(), True

        monkeypatch.setattr(tracked, "enqueue_generation", enqueue)
        out = tracked.sweep_universe_theses(db, limit=10)
        assert set(out["enqueued"]) == {"AHL", "MSB"}
        excluded = {item["ticker"]: item["reason"] for item in out["excluded"]}
        assert excluded["AHL-PD"] == "preferente de AHL: la tesis la lleva la ordinaria"
        assert "fondo/ETF" in excluded["USO"]
        assert "USO" not in calls and "AHL-PD" not in calls
    engine.dispose()


def test_sweep_declara_nd_a_capital_markets_salvo_tickers_con_motor(monkeypatch):
    from datetime import date

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models import Tenant
    from app.models.entities import Base, InstrumentReference
    from app.services import tracked_analysis as tracked
    from tests.test_tracked_analysis import _company, _watch

    monkeypatch.setenv("THESIS_UNIVERSE_SWEEP_TENANTS", "all")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="t1"))
        db.commit()
        db.info.update(tenant_id=1, user_id="u1")
        _company(db, "JEF")
        _company(db, "KKR")
        _company(db, "SAN")
        for ticker in ("JEF", "KKR"):
            db.add(
                InstrumentReference(
                    ticker_normalized=ticker,
                    name=f"{ticker} ref",
                    industry="Capital Markets",
                    currency="USD",
                    as_of=date(2026, 10, 1),
                    source="financedatabase",
                )
            )
        db.commit()
        _watch(db, "SAN")
        calls = []

        def enqueue(db, ticker, **kwargs):
            calls.append(ticker)
            return object(), True

        monkeypatch.setattr(tracked, "enqueue_generation", enqueue)
        out = tracked.sweep_universe_theses(db, limit=10)
        assert set(out["enqueued"]) == {"KKR", "SAN"}
        excluded = {item["ticker"]: item["reason"] for item in out["excluded"]}
        assert "N/D declarado" in excluded["JEF"]
        assert "JEF" not in calls
    engine.dispose()


def test_capital_markets_nd_sin_respaldo_por_multiplos():
    """El N/D declarado no se reabre con un valor «orientativo» por comparables:
    el motor esta en la lista sin respaldo sectorial."""
    from app.services.valuation_service import _NO_SECTOR_FALLBACK

    assert "nd_capital_markets" in _NO_SECTOR_FALLBACK


def test_capital_markets_nd_motor_registrado():
    from app.valuation.engines.registry import VALUATION_ENGINES, resolve

    db = _db()
    company = _company(db, "ZZCM", industry="Unknown")
    _ref(db, "ZZCM", "Capital Markets")
    engine = resolve(company)
    assert engine.key == "nd_capital_markets"
    assert VALUATION_ENGINES["nd_capital_markets"].key == "nd_capital_markets"
