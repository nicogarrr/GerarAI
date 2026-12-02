"""Helpers puros de thesis_service: nota de deuda, razones de exclusion,
linea de inputs estimados, metodo del valor razonable e inputs del pipeline."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, Document, FinancialFact
from app.services import thesis_service as ts


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="EXL", name="Exel", exchange="NASDAQ", currency="USD",
        sector="T", industry="T", company_type="stock", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


# --- _no_financial_debt_note -------------------------------------------------

def test_nota_deuda_transitoria_o_sin_fuente_es_none(db):
    company = _company(db)
    transitorio = FinancialFact(
        company_id=company.id, metric="net_debt", value=Decimal("0"), period="FY2024"
    )
    assert ts._no_financial_debt_note(transitorio) is None
    persistido = FinancialFact(
        company_id=company.id, metric="net_debt", value=Decimal("0"), period="FY2024"
    )
    db.add(persistido)
    db.commit()
    assert ts._no_financial_debt_note(persistido) is None


def test_nota_deuda_se_lee_de_la_metadata_del_documento(db):
    company = _company(db)
    doc = Document(
        company_id=company.id, title="10-K", source_type="SEC",
        metadata_={"net_debt_no_financial_debt_periods": {"FY2024": "sin deuda financiera reportada"}},
    )
    db.add(doc)
    db.commit()
    fact = FinancialFact(
        company_id=company.id, metric="net_debt", value=Decimal("0"), period="FY2024",
        source_id=doc.id,
    )
    db.add(fact)
    db.commit()
    assert ts._no_financial_debt_note(fact) == "sin deuda financiera reportada"
    fact.period = "FY2023"
    assert ts._no_financial_debt_note(fact) is None


# --- _excluded_reason_es -----------------------------------------------------

def test_exclusion_por_componentes():
    text = ts._excluded_reason_es(
        {"metric": "net_debt", "reason": "components_excluded", "available_period": "FY2023"}
    )
    assert "se deriva de deuda total y efectivo" in text
    assert "FY2023" in text


def test_exclusion_otro_motivo_con_defaults():
    text = ts._excluded_reason_es({"metric": "revenue", "reason": "period_mismatch"})
    assert "periodo desconocido" in text
    assert "desconocida" in text
    assert "no mezcla ejercicios" in text


# --- estimated_inputs_markdown ----------------------------------------------

def test_inputs_estimados_vacio_sin_items():
    assert ts.estimated_inputs_markdown({}) == ""


def test_inputs_estimados_formatea_y_marca_nd():
    text = ts.estimated_inputs_markdown({
        "estimated_inputs": [
            {"metric": "shares", "status": "raro", "value": 1234567, "method": None, "period": None, "note": None},
            {"metric": "net_debt", "status": "inferido", "value": "N/D", "method": "mediana", "period": "FY2024", "note": "ojo"},
        ]
    })
    assert "Inputs estimados" in text
    assert "1.234.567" in text
    assert "estimado" in text  # status desconocido cae en el default
    assert "cruce de fuentes" in text  # method ausente
    assert "N/D" in text  # valor no numerico y periodo ausente


# --- valuation_method_lines --------------------------------------------------

def test_metodo_sin_etiqueta_ni_aviso_no_anade_nada():
    assert ts.valuation_method_lines({"reverse_dcf": {"explanation_es": "x"}}) == []


def test_metodo_con_etiqueta_aviso_rango_y_reverse():
    lines = ts.valuation_method_lines({
        "valuation_label": "Capex normalizado",
        "valuation_notes": ["nota uno", "nota dos"],
        "plausibility_warning": {"message_es": "ojo con el multiplo"},
        "fair_value_range": {
            "low": 10, "high": 20, "currency": "USD",
            "components": [
                {"label": "DCF", "value": 15},
                {"label": "Multiplo", "value": "N/D"},  # no numerico: se salta
            ],
        },
        "reverse_dcf": {"explanation_es": "el precio descuenta un 30 %"},
    })
    assert lines[0] == "- Valor razonable: Capex normalizado (no es un dato reportado; método abajo)"
    assert "  - nota uno" in lines and "  - nota dos" in lines
    assert any(line == "- Aviso: ojo con el multiplo" for line in lines)
    rango = next(line for line in lines if line.startswith("- Rango de contraste"))
    assert "DCF" in rango and "Multiplo" not in rango
    assert lines[-1] == "- Qué descuenta el precio: el precio descuenta un 30 %"


def test_metodo_reverse_sin_etiqueta_no_se_muestra():
    lines = ts.valuation_method_lines({
        "plausibility_warning": {"message_es": "aviso"},
        "reverse_dcf": {"explanation_es": "no debe salir"},
    })
    assert lines == ["- Aviso: aviso"]


# --- _expert_inputs_from_pipeline -------------------------------------------

@pytest.mark.parametrize("pipeline", [None, "texto", {"stages": None}, {"stages": ["no-dict"]}])
def test_inputs_pipeline_sin_etapas_utiles(pipeline):
    assert ts._expert_inputs_from_pipeline(pipeline) == {}


def test_inputs_pipeline_error():
    assert ts._expert_inputs_from_pipeline({"error": "TimeoutError"}) == {"status": "error:TimeoutError"}


def test_inputs_pipeline_ok():
    out = ts._expert_inputs_from_pipeline({
        "stages": [
            {"name": "recopilador", "text": "inventario", "usage": {"t": 1}},
            {"name": "mezcla_analistas", "text": "mezcla"},
        ]
    })
    assert out["status"] == "ok"
    assert out["recopilador"] == {"text": "inventario", "usage": {"t": 1}}
    assert out["analista"] == {"text": "mezcla"}
    assert out["errors"] == []


def test_nota_deuda_documento_inexistente_es_none(db):
    company = _company(db)
    fact = FinancialFact(
        company_id=company.id, metric="net_debt", value=Decimal("0"), period="FY2024",
        source_id=999999,
    )
    db.add(fact)
    db.commit()
    assert ts._no_financial_debt_note(fact) is None


def test_inputs_pipeline_solo_una_etapa_tambien_es_ok():
    out = ts._expert_inputs_from_pipeline({"stages": [{"name": "recopilador", "text": "inventario"}]})
    assert out["status"] == "ok"
    assert out["recopilador"] == {"text": "inventario"}
    assert out["analista"] == {}


@pytest.mark.parametrize(
    ("status", "label"),
    [
        ("confirmed", "confirmado"),
        ("single_source", "estimado: una sola fuente, no oficial"),
        ("discrepancy", "estimado: fuentes en desacuerdo"),
        ("primary_only", "estimado: fuente oficial de otro cierre"),
    ],
)
def test_inputs_estimados_etiqueta_cada_estado(status, label):
    text = ts.estimated_inputs_markdown({
        "estimated_inputs": [{"metric": "net_debt", "status": status, "value": 1, "period": "FY2024"}]
    })
    assert f"({label};" in text


def test_inputs_estimados_periodo_ausente_es_nd():
    text = ts.estimated_inputs_markdown({
        "estimated_inputs": [{"metric": "net_debt", "status": "confirmed", "value": 1}]
    })
    assert "periodo N/D" in text


def test_inputs_estimados_estado_desconocido_cae_en_estimado():
    text = ts.estimated_inputs_markdown({
        "estimated_inputs": [{"metric": "net_debt", "status": "inventado", "value": 1, "period": "FY2024"}]
    })
    assert "(estimado;" in text
