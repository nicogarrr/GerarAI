"""Estado quema_de_caja (decision 7-dic-2026): la quema de caja es un hecho
con dato reportado y fuente, no un hueco de cobertura. El veredicto sale del
motor; la tesis no usa precio, se deduplica por firma y no puntua como final,
igual que insufficient_data, pero se mide aparte."""

from types import SimpleNamespace

import pytest

from app.services.thesis_service import ThesisService

VERDICT = (
    "Quema de caja: en el último ejercicio la empresa consumió caja "
    "(margen FCF -15.46 % reportado). Un modelo de descuento de flujos sobre "
    "caja negativa daría un valor por acción menor que cero, y el capital "
    "propio no vale menos de cero: no publicamos rango de valoración."
)


def _valuation(status="quema_de_caja", reason=VERDICT):
    trace = {"engine": "pre_revenue", "status": status}
    if reason is not None:
        trace["reason"] = reason
    return {
        "status": status,
        "publishable": False,
        "missing_inputs": ["non_negative_fcf_margin"],
        "trace": trace,
    }


def test_markdown_quema_de_caja_es_veredicto_no_hueco():
    md = ThesisService()._valuation_markdown(_valuation())
    # Igualdad exacta: el markdown del veredicto es contrato con el front.
    assert md == (
        "**SIN VALORACIÓN — quema de caja**\n\n"
        "Motor: Pre-ingresos\n\n"
        f"{VERDICT}\n\n"
        "GerarAI no publica un valor justo a partir de supuestos de arranque."
    )


def test_markdown_quema_de_caja_sin_reason_tiene_texto_honesto():
    md = ThesisService()._valuation_markdown(_valuation(reason=None))
    assert md == (
        "**SIN VALORACIÓN — quema de caja**\n\n"
        "Motor: Pre-ingresos\n\n"
        "La empresa quema caja (margen FCF reportado negativo).\n\n"
        "GerarAI no publica un valor justo a partir de supuestos de arranque."
    )


def test_rating_quema_de_caja_es_propio_no_insufficient():
    service = ThesisService()
    assert service._rating(0.5, True, "quema_de_caja") == "quema_de_caja"
    assert service._rating(None, True, "quema_de_caja") == "quema_de_caja"
    assert service._rating(0.5, False, "quema_de_caja") == "quema_de_caja"


def test_rating_insufficient_data_no_cambia():
    service = ThesisService()
    assert service._rating(0.5, True, "insufficient_data") == "insufficient_data"


def test_insufficient_result_default_status_y_campos_intactos():
    """El parametro status es opt-in: sin el, todo sigue insufficient_data."""
    from app.valuation.engines.base import insufficient_result

    result = insufficient_result(
        ticker="X",
        model_type="m",
        engine_key="e",
        current_price=None,
        missing_inputs=["a"],
        reason="r",
    )
    assert result["status"] == "insufficient_data"
    assert result["trace"]["status"] == "insufficient_data"
    assert result["trace"]["input_source"] == "insufficient_data"
    assert result["publishable"] is False
    assert result["trace"]["publishable"] is False
    assert result["missing_inputs"] == ["a"]
    assert result["trace"]["missing_inputs"] == ["a"]
    assert result["trace"]["reason"] == "r"


def test_standard_dcf_rechaza_quema_de_caja_con_veredicto():
    """Motor standard_dcf con margen FCF reportado negativo (ratio, unidad
    real de prod): mismo veredicto, nunca un valor por accion negativo."""
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models import Company, FinancialFact, MarketPrice
    from app.models.entities import Base
    from app.valuation.engines.standard_dcf import StandardDCFEngine

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        company = Company(
            ticker="BURN",
            name="BURN test",
            exchange="TEST",
            currency="USD",
            sector="Consumer",
            industry="Beverages",
            company_type="standard",
            valuation_model="standard_dcf",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
        db.add(company)
        db.flush()
        for metric, value in {
            "fcf_margin": "-0.1546",
            "revenue": "47000000000",
            "net_debt": "35000000000",
            "revenue_growth": "0.03",
            "shares_diluted": "4320000000",
        }.items():
            db.add(
                FinancialFact(
                    company_id=company.id,
                    metric=metric,
                    value=Decimal(value),
                    unit="decimal" if abs(float(value)) < 1 else "USD",
                    period="2024-12-31:FY",
                    fiscal_year=2024,
                    fiscal_quarter="FY",
                    source_type="quema_test",
                    is_reported=True,
                    confidence=Decimal("0.90"),
                )
            )
        db.add(
            MarketPrice(
                company_id=company.id,
                date=date(2026, 10, 30),
                close=Decimal("94.08"),
                adj_close=Decimal("94.08"),
                source="quema_test",
            )
        )
        db.commit()
        result = StandardDCFEngine().value(StandardDCFEngine().build_context(db, company, 94.08))
    assert result["status"] == "quema_de_caja"
    assert result["publishable"] is False
    assert "non_negative_fcf_margin" in result["missing_inputs"]
    assert result["trace"]["reason"] == (
        "Quema de caja: margen FCF reportado -15.46 %; un DCF FCFF "
        "sobre caja negativa daría un valor por acción menor que cero, y el "
        "capital propio no vale menos de cero: no publicamos rango de "
        "valoración. Hace falta un margen FCF normalizado con fuente o un "
        "modelo de funding-gap/dilución."
    )
    # La traza declara el origen real del dato y la cifra estructurada con su
    # unidad (el front la localiza en en/es sin parsear el texto).
    assert result["trace"]["input_source"] == "financial_facts"
    assert result["trace"]["reported_fcf_margin"] == pytest.approx(-0.1546)
    assert result["trace"]["reported_fcf_margin_unit"] == "decimal"
    for field in ("bear_value", "base_value", "bull_value", "expected_value"):
        assert result[field] is None, field


def test_fcf_margin_es_ratio_y_se_imprime_en_porcentaje():
    """Fija la unidad: fcf_margin viaja como RATIO (unidad "decimal") y todas
    las rutas lo imprimen como porcentaje con el mismo formato."""
    from tests.test_pre_revenue_negative_margin_guard import REPORTED_REASON

    assert "margen FCF reportado -15.46 %" in REPORTED_REASON  # ratio -0.1546
    assert "margen FCF reportado -15.46 %" in ("Quema de caja: margen FCF reportado -15.46 %; un DCF FCFF ")


def test_quema_de_caja_es_aprobable_e_insufficient_data_no():
    """Decision 7-dic-2026: quema_de_caja es un veredicto veraz y la tesis se
    puede aprobar/publicar; insufficient_data sigue sin tener nada que publicar."""
    from app.services.thesis_approval_service import _assert_approvable

    class _Db:
        info: dict = {}

        def scalar(self, *args, **kwargs):
            return None

    quema = SimpleNamespace(status="quema_de_caja", version=1, company_id=1, valuation_basis={})
    _assert_approvable(_Db(), quema)  # no levanta
    insufficient = SimpleNamespace(status="insufficient_data", version=1, company_id=1, valuation_basis={})
    with pytest.raises(ValueError, match="nothing to publish"):
        _assert_approvable(_Db(), insufficient)


class _ThesisRow:
    """Fila de tesis quema_de_caja como la persiste ThesisService: el motor
    devuelve todos los valores por accion a None y _dec los copia tal cual."""

    def __init__(self):
        self.id = 1
        self.company_id = 1
        self.version = 1
        self.status = "quema_de_caja"
        self.thesis_markdown = "**SIN VALORACIÓN — quema de caja**"
        self.executive_summary = VERDICT
        self.rating = "quema_de_caja"
        self.current_price = None
        self.bear_value = None
        self.base_value = None
        self.bull_value = None
        self.expected_value = None
        self.margin_of_safety = None
        self.data_confidence_score = 20
        self.source_coverage_score = 50
        self.red_team_score = 0
        self.valuation_risk_score = 45
        self.input_fingerprint = None
        self.hypothesis = None
        self.catalysts = None
        self.invalidation_criteria = None
        self.scenario_probabilities = None
        self.narrative_sections = None
        self.valuation_basis = None
        self.created_at = __import__("datetime").datetime.now(__import__("datetime").UTC)


def test_thesis_quema_de_caja_serializa_valores_nulos():
    """Contrato con el front (#7122): una tesis quema_de_caja sirve
    expected_value y margin_of_safety como null, nunca una cifra."""
    from app.schemas.api import ThesisOut

    out = ThesisOut.model_validate(_ThesisRow())
    assert out.expected_value is None
    assert out.margin_of_safety is None
    assert out.bear_value is None
    assert out.base_value is None
    assert out.bull_value is None
    assert out.margin_of_safety_status == "missing"


def test_input_source_default_sigue_siendo_insufficient_data():
    """El parametro input_source es opt-in en los tres helpers: quien no lo
    pasa (insuficiencia de datos normal) conserva "insufficient_data"."""
    from app.valuation.engines.base import (
        ValuationContext,
        insufficient_from_context,
        insufficient_with_moat,
    )

    company = SimpleNamespace(
        ticker="X", valuation_model="m", company_type="c", factor_tags=[], special_risks=[]
    )
    ctx = ValuationContext(db=None, company=company, snapshot=None, current_price=None, engine_key="e")
    assert insufficient_from_context(ctx, missing=[], reason="r")["trace"]["input_source"] == (
        "insufficient_data"
    )
    assert insufficient_with_moat(company, engine_key="e", current_price=None, missing=[], reason="r")[
        "trace"
    ]["input_source"] == ("insufficient_data")


def test_claims_quema_de_caja_objeto_propio_y_texto_del_motor():
    """El claim estructurado del veredicto lleva object quema_de_caja (no
    insufficient_data) y el texto sale del reason del motor, con fallback
    honesto cuando la traza no lo trae."""
    service = ThesisService()
    company = SimpleNamespace(ticker="BURN", company_type="standard", valuation_model="standard_dcf")
    blocked = [
        c for c in service._build_claims(company, {}, _valuation()) if c["predicate"] == "valuation_status"
    ]
    assert len(blocked) == 1
    assert blocked[0]["object"] == "quema_de_caja"
    assert blocked[0]["claim"] == f"El valor razonable de BURN no se publica: {VERDICT}."

    sin_reason = [
        c
        for c in service._build_claims(company, {}, _valuation(reason=None))
        if c["predicate"] == "valuation_status"
    ][0]
    assert sin_reason["claim"] == (
        "El valor razonable de BURN no se publica: quema de caja (margen FCF reportado negativo)."
    )


def test_markdown_quema_de_caja_sin_traza_declara_motor_desconocido():
    """Sin traza no se inventa el motor: 'desconocido', no un nombre plausible."""
    md = ThesisService()._valuation_markdown({"status": "quema_de_caja"})
    assert md == (
        "**SIN VALORACIÓN — quema de caja**\n\n"
        "Motor: desconocido\n\n"
        "La empresa quema caja (margen FCF reportado negativo).\n\n"
        "GerarAI no publica un valor justo a partir de supuestos de arranque."
    )


@pytest.fixture()
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    yield session
    session.close()


def _company_row(db, ticker):
    from app.models.entities import Company

    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NYSE",
        currency="USD",
        company_type="listed",
        valuation_model="pre_revenue",
    )
    db.add(company)
    db.flush()
    return company


def test_live_quema_da_bloque_con_veredicto_no_gap_no_value(db, monkeypatch):
    """Camino LIVE: una corrida quema_de_caja produce EngineBlock con el
    veredicto del motor; el «Sin valor justo» nunca cae al gap no_value_live
    (el motor SI respondio: hay un hecho medido, no una ausencia)."""
    from datetime import date

    from app.services import fair_value_service as fvs

    company = _company_row(db, "QLIVE")
    db.commit()

    class Quema:
        def value_company(self, _db, _c):
            return {**_valuation(), "expected_value": None}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", Quema)
    out = fvs.resolve_fair_value(db, company, live=True, today=date(2026, 12, 7))
    assert out["value"] is None and out["source"] is None
    assert "Quema de caja" in out["reason"]
    assert "no dio un valor por acción positivo" not in out["reason"]


def test_live_quema_reason_no_lista_inputs_que_faltan(db, monkeypatch):
    """En quema_de_caja el motivo es el veredicto (dato reportado); la lista de
    inputs que faltan del motor pre_revenue («faltan non_negative_fcf_margin»)
    no puede colarse en el texto: seria leer un hecho como un hueco."""
    from datetime import date

    from app.services import fair_value_service as fvs

    company = _company_row(db, "QLIVE2")
    db.commit()

    class Quema:
        def value_company(self, _db, _c):
            return {**_valuation(), "expected_value": None}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", Quema)
    out = fvs.resolve_fair_value(db, company, live=True, today=date(2026, 12, 7))
    assert "non_negative_fcf_margin" not in out["reason"]
    assert "faltan" not in out["reason"]
    assert "Quema de caja" in out["reason"]


def test_status_no_listado_draft_no_infiere_bloque(db, monkeypatch):
    """Test negativo: un modelo en draft (status no listado) no genera
    EngineBlock aunque su traza parezca un veredicto, ni en el camino
    persistido ni en el live; solo insufficient_data y quema_de_caja infieren."""
    from datetime import date

    from app.models.entities import ValuationModel
    from app.services import fair_value_service as fvs

    company = _company_row(db, "QDRAFT")
    db.add(
        ValuationModel(
            company_id=company.id,
            model_type="pre_revenue",
            version=1,
            status="draft",
            calculation_trace=_valuation()["trace"],
        )
    )
    db.commit()
    _engines, blocks = fvs.persisted_engine_readings(db, [int(company.id)])
    assert int(company.id) not in blocks

    class Draft:
        def value_company(self, _db, _c):
            return {
                "status": "draft",
                "publishable": False,
                "expected_value": None,
                "trace": _valuation()["trace"],
            }

    monkeypatch.setattr("app.services.valuation_service.ValuationService", Draft)
    out = fvs.resolve_fair_value(db, company, live=True, today=date(2026, 12, 7))
    assert "Quema de caja" not in out["reason"]
    assert "no dio un valor por acción positivo" in out["reason"]


def test_quema_persistida_nunca_tiene_outputs_con_cifra(db):
    """Contrato que sostiene la equivalencia de los consumidores (own_by_model
    en fair_value y candidatos de margen en screener): un veredicto
    quema_de_caja se persiste SIN filas ValuationOutput —margen y valores son
    None—, asi que aunque un consumidor lo incluyera entre los candidatos no
    habria cifra que leer."""
    from sqlalchemy import func, select

    from app.models.entities import ValuationOutput
    from app.services.valuation_service import ValuationService

    company = _company_row(db, "QPERSIST")
    db.commit()
    model = ValuationService().persist_output(db, company, _valuation(), commit=True)
    assert model.status == "quema_de_caja"
    n_outputs = db.scalar(
        select(func.count())
        .select_from(ValuationOutput)
        .where(ValuationOutput.valuation_model_id == model.id)
    )
    assert n_outputs == 0
