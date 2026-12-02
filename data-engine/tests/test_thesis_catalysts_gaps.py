"""_catalysts y _invalidation_criteria: huecos de rama.

Las fechas se construyen relativas a hoy: la cadencia y la ventana de 400/180
días dependen del calendario real.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    DividendRecord,
    Document,
    EarningsDate,
)
from app.services.thesis_service import ThesisService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="KO", name="KO Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_earnings_con_hora_y_prevision_se_conservan():
    ev = {"sources": {"earnings": {"status": "ok", "next_date": "2027-01-15",
                                   "time": "AMC", "eps_forecast": 1.25}}}
    cats = ThesisService()._catalysts(ev)
    assert cats[0]["source"] == "earnings_calendar"
    assert cats[0]["time"] == "AMC"
    assert cats[0]["eps_forecast"] == 1.25


def test_misma_etiqueta_y_fecha_no_duplica(db, monkeypatch):
    """Dos catalizadores oficiales con la misma etiqueta y fecha se deduplican."""
    import app.services.official_catalysts as official_mod

    company = _company(db)
    duplicado = {"title": "Acuerdo de lanzamiento", "kind": "contract", "date": "2027-01-10"}
    monkeypatch.setattr(official_mod, "catalysts_for", lambda db, company: [duplicado, dict(duplicado)])
    cats = ThesisService()._catalysts({}, db=db, company=company)
    assert [c["label"] for c in cats].count("Acuerdo de lanzamiento") == 1


def test_catalizador_oficial_sin_fecha_ni_url(db, monkeypatch):
    import app.services.official_catalysts as official_mod

    company = _company(db)
    monkeypatch.setattr(official_mod, "catalysts_for", lambda db, company: [
        {"title": "Catalizador sin fecha", "kind": "contract"},
    ])
    cats = ThesisService()._catalysts({}, db=db, company=company)
    (cat,) = [c for c in cats if c["source"] == "official_catalyst"]
    assert "date" not in cat and "url" not in cat and "amount" not in cat


def test_nota_ir_con_fecha_anunciada_entra_como_estimada_con_base_y_url(db):
    company = _company(db)
    futuro = date.today() + timedelta(days=30)
    titulo = "KO Co announces results on " + futuro.strftime("%B") + f" {futuro.day}, {futuro.year}"
    db.add(Document(company_id=company.id, title=titulo, source_type="IR",
                    source_url="https://ir.example.com/nota", published_at=datetime.now(UTC)))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    (cat,) = [c for c in cats if c["source"] == "ir_announcement"]
    assert cat["date"] == futuro.isoformat()
    assert cat["basis"] == titulo[:200]
    assert cat["url"] == "https://ir.example.com/nota"


def test_cadencia_sec_estima_el_proximo_informe(db):
    company = _company(db)
    for dias in (180, 90):
        db.add(Document(company_id=company.id, title="10-Q trimestral", source_type="SEC",
                        published_at=datetime.now(UTC) - timedelta(days=dias)))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    (cat,) = [c for c in cats if c["source"] == "sec_filing_cadence"]
    assert cat["estimated"] is True
    assert date.fromisoformat(cat["date"]) > date.today()


def test_cadencia_de_resultados_estima_la_proxima_fecha(db):
    company = _company(db)
    for dias in (190, 100):
        db.add(EarningsDate(ticker="KO", event_date=date.today() - timedelta(days=dias),
                            source="yahoo", source_label="Yahoo"))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    (cat,) = [c for c in cats if c["source"] == "earnings_cadence"]
    assert cat["estimated"] is True
    assert date.fromisoformat(cat["date"]) > date.today()


def test_cadencia_de_dividendos_estima_la_proxima_ex_date(db):
    company = _company(db)
    for dias in (190, 100):
        db.add(DividendRecord(company_id=company.id, ex_date=date.today() - timedelta(days=dias),
                              amount=1, currency="USD", source="yfinance"))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    (cat,) = [c for c in cats if c["source"] == "dividend_cadence"]
    assert cat["estimated"] is True


def test_catalizador_oficial_con_importe_lo_declara(db, monkeypatch):
    import app.services.official_catalysts as official_mod

    company = _company(db)
    monkeypatch.setattr(official_mod, "catalysts_for", lambda db, company: [
        {"title": "Acuerdo de lanzamiento", "kind": "contract", "date": "2027-01-10",
         "url": "https://ir.example.com/acuerdo", "amount_for_company": "200 MUSD"},
    ])
    cats = ThesisService()._catalysts({}, db=db, company=company)
    (cat,) = [c for c in cats if c["source"] == "official_catalyst"]
    assert cat["amount"] == "200 MUSD"
    assert cat["date"] == "2027-01-10"
    assert cat["url"] == "https://ir.example.com/acuerdo"


# --- _invalidation_criteria ---------------------------------------------------

def test_criterios_precio_bajo_el_valor_base():
    valuation = {"current_price": 10.0, "base_value": 20.0, "margin_of_safety": 0.5}
    criteria = ThesisService()._invalidation_criteria(SimpleNamespace(), valuation)
    assert any("supera de forma sostenida el valor base (20.00)" in c for c in criteria)


def test_criterios_precio_sobre_base_declara_los_dos_benchmarks():
    valuation = {"current_price": 30.0, "base_value": 20.0,
                 "margin_of_safety": 0.1, "expected_value": 40.0}
    criteria = ThesisService()._invalidation_criteria(SimpleNamespace(), valuation)
    assert any("ya supera el valor del escenario base (20.00)" in c for c in criteria)
    assert any("benchmark distinto del escenario base" in c for c in criteria)


def test_criterios_sin_precio_con_margen_positivo():
    valuation = {"current_price": None, "base_value": 20.0, "margin_of_safety": 0.2}
    criteria = ThesisService()._invalidation_criteria(SimpleNamespace(), valuation)
    assert any("el margen de seguridad desaparece" in c for c in criteria)


def test_nota_ir_sin_url_no_lleva_url(db):
    company = _company(db)
    futuro = date.today() + timedelta(days=30)
    titulo = "KO Co announces results on " + futuro.strftime("%B") + f" {futuro.day}, {futuro.year}"
    db.add(Document(company_id=company.id, title=titulo, source_type="IR",
                    published_at=datetime.now(UTC)))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    (cat,) = [c for c in cats if c["source"] == "ir_announcement"]
    assert cat["basis"] == titulo[:200]
    assert "url" not in cat


def test_criterios_precio_sobre_base_sin_margen_ni_esperado():
    valuation = {"current_price": 30.0, "base_value": 20.0}
    criteria = ThesisService()._invalidation_criteria(SimpleNamespace(), valuation)
    assert any("ya supera el valor del escenario base" in c for c in criteria)
    assert not any("benchmark distinto" in c for c in criteria)


def test_criterios_reverse_dcf_y_moat_en_deterioro():
    valuation = {"reverse_dcf": {"required_revenue_growth": 0.15},
                 "moat": {"moats": [{"type": "escala", "trend": "declining"},
                                    {"type": "red", "trend": "stable"}]}}
    criteria = ThesisService()._invalidation_criteria(SimpleNamespace(), valuation)
    assert any("reverse DCF" in c for c in criteria)
    assert any("escala" in c and "red" not in c for c in criteria)


def test_criterios_sin_datos_declara_formacion():
    criteria = ThesisService()._invalidation_criteria(SimpleNamespace(), {})
    assert criteria == ["Tesis en formación: sin criterios automáticos hasta completar la valoración."]


def test_earnings_sin_hora_ni_prevision_no_los_inventa():
    ev = {"sources": {"earnings": {"status": "ok", "next_date": "2027-01-15"}}}
    (cat,) = ThesisService()._catalysts(ev)
    assert "time" not in cat and "eps_forecast" not in cat


def test_con_fecha_en_evidence_no_se_consulta_la_tabla(db):
    """La fecha declarada en evidence manda: la tabla EarningsDate ni se mira."""
    company = _company(db)
    db.add(EarningsDate(ticker="KO", event_date=date.today() + timedelta(days=20),
                        source="yahoo", source_label="Yahoo"))
    db.commit()
    ev = {"sources": {"earnings": {"status": "ok", "next_date": "2027-01-15"}}}
    cats = ThesisService()._catalysts(ev, db=db, company=company)
    assert [c["date"] for c in cats if c["source"] == "earnings_calendar"] == ["2027-01-15"]


def test_nota_ir_con_fecha_a_mas_de_400_dias_no_entra(db):
    company = _company(db)
    lejos = date.today() + timedelta(days=401)
    titulo = "KO Co announces results on " + lejos.strftime("%B") + f" {lejos.day}, {lejos.year}"
    db.add(Document(company_id=company.id, title=titulo, source_type="IR",
                    published_at=datetime.now(UTC)))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    assert [c for c in cats if c["source"] == "ir_announcement"] == []


def test_nota_ir_con_fecha_de_hoy_no_es_futura(db):
    company = _company(db)
    hoy = date.today()
    titulo = "KO Co announces results on " + hoy.strftime("%B") + f" {hoy.day}, {hoy.year}"
    db.add(Document(company_id=company.id, title=titulo, source_type="IR",
                    published_at=datetime.now(UTC)))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    assert [c for c in cats if c["source"] == "ir_announcement"] == []


def test_nota_ir_no_se_ensalza_si_ya_hay_catalizadores_reales(db):
    """El fallback IR solo corre cuando NO hay ninguna fecha real."""
    company = _company(db)
    futuro = date.today() + timedelta(days=30)
    titulo = "KO Co announces results on " + futuro.strftime("%B") + f" {futuro.day}, {futuro.year}"
    db.add(Document(company_id=company.id, title=titulo, source_type="IR",
                    published_at=datetime.now(UTC)))
    db.commit()
    ev = {"sources": {"earnings": {"status": "ok", "next_date": "2027-01-15"}}}
    cats = ThesisService()._catalysts(ev, db=db, company=company)
    assert [c["source"] for c in cats] == ["earnings_calendar"]


def test_documento_no_ir_no_alimenta_el_fallback(db):
    company = _company(db)
    futuro = date.today() + timedelta(days=30)
    titulo = "KO Co announces results on " + futuro.strftime("%B") + f" {futuro.day}, {futuro.year}"
    db.add(Document(company_id=company.id, title=titulo, source_type="press_release",
                    published_at=datetime.now(UTC)))
    db.commit()
    cats = ThesisService()._catalysts({}, db=db, company=company)
    assert [c for c in cats if c["source"] == "ir_announcement"] == []
