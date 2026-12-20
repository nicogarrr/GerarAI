"""Precedencia tesis/motor: frescura de inputs y version del motor.

Una tesis publicada de menos de 180 dias ganaba SIEMPRE al motor, aunque
hubiera datos mas recientes que ella o el motor hubiera cambiado de version.
Ahora gana solo si sus inputs siguen vigentes y salio del motor actual; si
pierde, la ficha dice por que (reason/thesis_displaced) y, cuando no hay
motor publicable, la cifra revisada se sigue sirviendo marcada: nunca se
oculta el numero.
"""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import i18n
from app.models.entities import (
    Base,
    Company,
    FinancialFact,
    ThesisVersion,
    ValuationModel,
    ValuationOutput,
)
from app.services import fair_value_service as fvs
from app.services.fair_value_service import Candidate, choose
from app.valuation.engines.base import MODEL_VERSION

TODAY = date(2026, 11, 4)
THESIS_STAMP = datetime(2026, 11, 1, 12, 0)


# ---------------------------------------------------------------- choose()


def test_fresh_thesis_with_newer_inputs_loses_to_publishable_engine():
    thesis = Candidate(
        value=150.0, as_of=TODAY - timedelta(days=3), thesis_version=3, inputs_fresh=False
    )
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(thesis, engine, today=TODAY)
    assert (out["value"], out["source"], out["rule"]) == (90.0, "motor", "motor_publicable")
    assert out["thesis_displaced"] == {"version": 3, "cause": "inputs_nuevos"}
    assert "datos más recientes" in out["reason"]


def test_fresh_thesis_from_previous_model_loses_to_publishable_engine():
    thesis = Candidate(
        value=150.0, as_of=TODAY - timedelta(days=3), thesis_version=2, model_current=False
    )
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(thesis, engine, today=TODAY)
    assert out["source"] == "motor"
    assert out["thesis_displaced"] == {"version": 2, "cause": "modelo_anterior"}
    assert "versión anterior del motor" in out["reason"]


def test_unknown_freshness_is_neutral_and_keeps_the_reviewed_figure():
    # None = sin evidencia (tesis anterior a la señal engine_version, o inputs
    # no comprobables): NO desplaza. La cifra revisada no se esconde por no
    # poder comprobar.
    thesis = Candidate(
        value=150.0,
        as_of=TODAY - timedelta(days=3),
        thesis_version=3,
        inputs_fresh=None,
        model_current=None,
    )
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(thesis, engine, today=TODAY)
    assert (out["source"], out["rule"]) == ("tesis", "tesis_vigente")
    assert "thesis_displaced" not in out
    assert out["reason"] is None


def test_confirmed_fresh_inputs_and_current_model_keep_the_thesis():
    thesis = Candidate(
        value=150.0,
        as_of=TODAY - timedelta(days=3),
        thesis_version=3,
        inputs_fresh=True,
        model_current=True,
    )
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    assert choose(thesis, engine, today=TODAY)["rule"] == "tesis_vigente"


def test_displaced_thesis_keeps_its_number_visible_without_publishable_engine():
    # Sin motor publicable la tesis desplazada se sigue sirviendo (la cifra
    # revisada no se oculta), marcada como antigua y con el motivo a la vista.
    thesis = Candidate(
        value=150.0, as_of=TODAY - timedelta(days=3), thesis_version=3, inputs_fresh=False
    )
    engine = Candidate(value=90.0, as_of=TODAY, publishable=False)
    out = choose(thesis, engine, today=TODAY)
    assert (out["value"], out["source"], out["stale"]) == (150.0, "tesis", True)
    assert out["rule"] == "tesis_inputs_nuevas"
    assert "datos más recientes" in out["reason"]


def test_displaced_thesis_keeps_its_number_visible_without_engine_at_all():
    thesis = Candidate(
        value=150.0, as_of=TODAY - timedelta(days=3), thesis_version=3, model_current=False
    )
    out = choose(thesis, None, today=TODAY)
    assert (out["value"], out["source"], out["stale"]) == (150.0, "tesis", True)
    assert out["rule"] == "tesis_modelo_anterior"
    assert "versión anterior del motor" in out["reason"]


def test_newer_inputs_cause_wins_over_previous_model_cause():
    thesis = Candidate(
        value=150.0,
        as_of=TODAY - timedelta(days=3),
        thesis_version=3,
        inputs_fresh=False,
        model_current=False,
    )
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(thesis, engine, today=TODAY)
    assert out["thesis_displaced"]["cause"] == "inputs_nuevos"


def test_displaced_reason_is_english_in_english_scope(monkeypatch):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        thesis = Candidate(
            value=150.0, as_of=TODAY - timedelta(days=3), thesis_version=3, inputs_fresh=False
        )
        engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
        out = choose(thesis, engine, today=TODAY)
        assert "newer data" in out["reason"]
    finally:
        i18n.reset_language_scope(token)


# ------------------------------------------------------- integración (sqlite)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    yield session
    session.close()


def _company(db, ticker):
    company = Company(ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
                      company_type="listed", valuation_model="dcf")
    db.add(company)
    db.flush()
    return company


def _publishable_model(db, company):
    # La compuerta de publicación exige un modelo verificado: sin él la tesis
    # archivada no es evidencia de una valoración publicable (regla previa).
    from app.models import FundamentalModelVersion

    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="test", algorithm_version="test",
        framework_key="dcf", horizon_years=10, status="ok", publishable=True,
        input_fingerprint="input", forecast_fingerprint="forecast",
        market_snapshot_fingerprint="market", valuation_snapshot_fingerprint="valuation",
    ))


def _thesis(db, company, *, basis=None, stamp=THESIS_STAMP):
    _publishable_model(db, company)
    thesis = ThesisVersion(
        company_id=company.id, version=1, status="published", expected_value=150,
        thesis_markdown="t", executive_summary="s",
        valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share", **(basis or {})},
    )
    db.add(thesis)
    db.flush()
    thesis.updated_at = stamp
    db.flush()
    return thesis


def _engine_output(db, company, *, status, expected, version=1):
    model = ValuationModel(company_id=company.id, model_type="dcf", version=version,
                           status=status, calculation_trace={})
    db.add(model)
    db.flush()
    db.add(ValuationOutput(valuation_model_id=model.id, scenario="base",
                           value_per_share=expected,
                           output_payload={"expected_value": expected, "base_value": expected, "value_currency": "USD", "value_per_share_basis": "ordinary_share"}))
    db.flush()


def test_candidates_flags_inputs_newer_than_thesis(db):
    company = _company(db, "STALEIN")
    _thesis(db, company)
    fact = FinancialFact(company_id=company.id, metric="revenue", value=10, period="FY",
                         fiscal_year=2026, source_type="sec")
    db.add(fact)
    db.flush()
    fact.updated_at = datetime(2026, 11, 3, 12, 0)  # posterior a la tesis
    db.commit()
    candidate = fvs.thesis_candidates(db, [company.id])[company.id]
    assert candidate.inputs_fresh is False


def test_candidates_fresh_when_no_input_is_newer(db):
    company = _company(db, "FRESHIN")
    _thesis(db, company)
    fact = FinancialFact(company_id=company.id, metric="revenue", value=10, period="FY",
                         fiscal_year=2026, source_type="sec")
    db.add(fact)
    db.flush()
    fact.updated_at = datetime(2026, 10, 30, 12, 0)  # anterior a la tesis
    db.commit()
    candidate = fvs.thesis_candidates(db, [company.id])[company.id]
    assert candidate.inputs_fresh is True


def test_candidates_flags_previous_engine_version(db):
    company = _company(db, "OLDMODEL")
    _thesis(db, company, basis={"engine_version": "valuation-engines-v1"})
    db.commit()
    candidate = fvs.thesis_candidates(db, [company.id])[company.id]
    assert candidate.model_current is False


def test_candidates_confirms_current_engine_version(db):
    company = _company(db, "CURMODEL")
    _thesis(db, company, basis={"engine_version": MODEL_VERSION})
    db.commit()
    candidate = fvs.thesis_candidates(db, [company.id])[company.id]
    assert candidate.model_current is True


def test_candidates_without_engine_version_is_neutral(db):
    # Tesis anterior a la señal (sin engine_version persistido): None, y por
    # tanto NO desplaza la cifra revisada (decisión documentada).
    company = _company(db, "NOSIGNAL")
    _thesis(db, company, basis={"expected_value": 150})
    db.commit()
    candidate = fvs.thesis_candidates(db, [company.id])[company.id]
    assert candidate.model_current is None


def test_batch_serves_engine_and_explains_when_thesis_is_displaced(db):
    company = _company(db, "DISPLACED")
    _thesis(db, company, basis={"engine_version": "valuation-engines-v1"})
    _engine_output(db, company, status="final", expected=90.0)
    db.commit()
    out = fvs.resolve_fair_values(db, [company])[company.id]
    assert (out["value"], out["source"]) == (90.0, "motor")
    assert out["thesis_displaced"] == {"version": 1, "cause": "modelo_anterior"}
    assert "versión anterior del motor" in out["reason"]


def test_single_resolve_recalculates_live_only_when_thesis_is_displaced(db, monkeypatch):
    displaced = _company(db, "LIVEYES")
    _thesis(db, displaced, basis={"engine_version": "valuation-engines-v1"})
    fresh = _company(db, "LIVENO")
    _thesis(db, fresh, basis={"engine_version": MODEL_VERSION})
    db.commit()

    calls = []

    def fake_value_company(self, db_, company_):
        calls.append(company_.ticker)
        return {"publishable": True, "expected_value": 90.0, "base_value": 90.0, "value_currency": "USD", "value_per_share_basis": "ordinary_share"}

    from app.services.valuation_service import ValuationService

    monkeypatch.setattr(ValuationService, "value_company", fake_value_company)
    out = fvs.resolve_fair_value(db, displaced, live=True, today=TODAY)
    assert calls == ["LIVEYES"]  # la tesis desplazada dispara el recálculo
    assert (out["value"], out["source"]) == (90.0, "motor")
    out = fvs.resolve_fair_value(db, fresh, live=True, today=TODAY)
    assert calls == ["LIVEYES"]  # la tesis vigente no paga el cálculo
    assert (out["value"], out["source"]) == (150.0, "tesis")


def test_live_engine_warnings_reach_user_reading_and_thesis_label_is_unchanged(db, monkeypatch):
    displaced = _company(db, "WLIVEYES")
    _thesis(db, displaced, basis={"engine_version": "valuation-engines-v1"})
    fresh = _company(db, "WLIVENO")
    _thesis(db, fresh, basis={"engine_version": MODEL_VERSION})
    db.commit()
    long_detail = "x" * 500

    def fake_value_company(self, db_, company_):
        return {
            "publishable": True, "expected_value": 90.0, "base_value": 90.0,
            "value_currency": "USD", "value_per_share_basis": "ordinary_share",
            "warnings": [
                {"detail": " P/B acotado a 3,00x. "}, {"detail": "P/B acotado a 3,00x."},
                {"detail": 7}, {"detail": "   "}, {"detail": long_detail}, "bad",
            ],
        }

    from app.services.valuation_service import ValuationService

    monkeypatch.setattr(ValuationService, "value_company", fake_value_company)
    out = fvs.resolve_fair_value(db, displaced, live=True, today=TODAY)
    assert out["source"] == "motor"
    assert out["warnings"] == ["P/B acotado a 3,00x.", "x" * fvs.WARNING_MAX_CHARS]
    assert out["label"].endswith("con avisos del modelo")
    thesis_out = fvs.resolve_fair_value(db, fresh, live=True, today=TODAY)
    assert thesis_out["source"] == "tesis"
    assert "warnings" not in thesis_out and "avisos" not in thesis_out["label"]


def test_engine_warnings_cap_count_and_ignore_non_text():
    items = [{"detail": f"aviso {i}"} for i in range(20)]
    assert len(fvs._engine_warnings({"warnings": items})) == fvs.WARNING_MAX_ITEMS
    assert fvs._engine_warnings({"warnings": [{"detail": 7}, {"detail": None}]}) == ()


def test_plausibility_warning_travels_with_canonical_reading():
    # A22: el aviso de banda 0,2x-5x vivia solo en la vista de valoracion;
    # la lectura canonica (ficha, PDF, watchlist) servia la cifra sin el.
    warning = {"code": "fair_value_far_from_price", "ratio_to_price": 26.84,
               "band": [0.2, 5.0], "message_es": "El valor del DCF es 26,84 veces el precio."}
    engine = Candidate(value=322.04, as_of=TODAY, publishable=True,
                       plausibility_warning=fvs._plausibility_warning({"plausibility_warning": warning}))
    out = choose(None, engine, today=TODAY)
    assert out["plausibility_warning"]["ratio_to_price"] == 26.84
    assert out["label"].endswith("fuera de banda de plausibilidad")
    # Sin aviso no se inventa la clave; un aviso malformado se descarta.
    clean = choose(None, Candidate(value=100.0, as_of=TODAY), today=TODAY)
    assert "plausibility_warning" not in clean
    assert fvs._plausibility_warning({"plausibility_warning": {"message_es": ""}}) is None
    assert fvs._plausibility_warning({"plausibility_warning": "x"}) is None


def test_extreme_nonpublishable_engine_value_is_quarantined_with_reason():
    # Cuarentena general: extremo (27x y 0,1x) + no publicable = sin cifra,
    # sin rango y sin ratio en la lectura canónica; el motivo viaja visible.
    for ratio in (26.84, 0.1):
        warning = {"code": "fair_value_far_from_price", "ratio_to_price": ratio,
                   "band": [0.2, 5.0], "message_es": "fuera de banda"}
        engine = Candidate(
            value=322.04, as_of=TODAY, publishable=False,
            range_low=200.0, range_high=400.0,
            plausibility_warning=fvs._plausibility_warning({"plausibility_warning": warning}),
        )
        out = choose(None, engine, today=TODAY)
        assert out["value"] is None and out["scenario_range"] is None
        assert out["source"] is None and out["publishable"] is False
        assert out["rule"] == "motor_orientativo_cuarentena_extremo"
        assert out["quarantined"] is True
        assert "cuarentena" in out["reason"] and "0,2x" in out["reason"]
        assert "plausibility_warning" not in out and "322" not in out["reason"]


def test_indicative_inside_band_and_publishable_extreme_stay_visible():
    # Dentro de banda el orientativo se enseña etiquetado; el extremo
    # publicable se enseña con su aviso (sin margen lo decide el frontend).
    indicative = choose(None, Candidate(value=90.0, as_of=TODAY, publishable=False), today=TODAY)
    assert indicative["value"] == 90.0 and indicative["source"] == "motor_orientativo"
    warning = {"code": "fair_value_far_from_price", "ratio_to_price": 0.9,
               "band": [0.2, 5.0], "message_es": "aviso heredado"}
    stale_warning = Candidate(
        value=90.0, as_of=TODAY, publishable=False,
        plausibility_warning=fvs._plausibility_warning({"plausibility_warning": warning}),
    )
    assert choose(None, stale_warning, today=TODAY)["value"] == 90.0


@pytest.mark.parametrize("ratio,publishable", [(100, False), (0.05, False), (5, False), (100, True)])
@pytest.mark.parametrize("persisted", [False, True])
def test_engine_band_uses_same_run_price_without_engine_warning(db, monkeypatch, ratio, publishable, persisted):
    from app.services.valuation_service import ValuationService

    company = _company(db, "BAND")
    payload = {
        "model_type": "relative_multiples", "status": "ok" if publishable else "partial",
        "publishable": publishable, "value_currency": "USD",
        "value_per_share_basis": "ordinary_share", "current_price": 10.0,
        "expected_value": ratio * 10, "base_value": ratio * 10,
    }
    if persisted:
        model = ValuationService().persist_output(db, company, payload)
        model.created_at = datetime(2026, 11, 4, 12)
        db.commit()
    else:
        monkeypatch.setattr(ValuationService, "value_company", lambda self, db, company: payload)
    result = fvs.resolve_fair_value(db, company, live=not persisted, today=TODAY)
    if publishable:
        # 100x «publicable» sin revisión explícita: degradado y en
        # cuarentena fuera de 0,2x-5x, igual que el orientativo.
        assert result["value"] is None
        assert result["publishable"] is False
        assert result["quarantined"] is True
        assert "plausibility_explicit_review_required" in (
            result["publication_blockers"]
        )
    elif ratio in (0.05, 100):
        assert result["value"] is None
        assert result["quarantined"] is True
    else:
        assert result["value"] == ratio * 10
        assert result["source"] == "motor_orientativo"


def test_engine_band_does_not_compare_ordinary_value_with_adr_price():
    payload = {
        "adr_ratio": 8, "expected_value": 1.0, "current_price": 8.0,
        "listed_share_values": {"expected": 8.0},
    }
    assert fvs._engine_plausibility_warning(payload, fvs._engine_value(payload)) is None


def test_choose_computes_band_without_engine_warning_brm04():
    # BRM-04: la banda se calcula en el punto único choose() desde el
    # precio comparable de la corrida, aunque el motor (relative_multiples,
    # ddm, sotp, sector, pre_revenue, commodity) no emita el aviso.
    for value in (1000.0, 0.5):  # 100x y 0,05x frente a precio 10
        engine = Candidate(value=value, as_of=TODAY, publishable=False,
                           comparable_price=10.0)
        out = choose(None, engine, today=TODAY)
        assert out["value"] is None and out["quarantined"] is True
        assert out["rule"] == "motor_orientativo_cuarentena_extremo"
    # Dentro de banda el orientativo se sirve; sin precio comparable no se
    # inventa la banda ni se cuarentena por sospecha.
    inside = Candidate(value=40.0, as_of=TODAY, publishable=False,
                       comparable_price=10.0)
    assert choose(None, inside, today=TODAY)["value"] == 40.0
    no_price = Candidate(value=1000.0, as_of=TODAY, publishable=False)
    assert choose(None, no_price, today=TODAY)["value"] == 1000.0
    # Publicable extremo sin aviso del motor ni revisión explícita: se
    # degrada y entra en cuarentena fuera de 0,2x-5x, con el bloqueo.
    publishable = Candidate(value=1000.0, as_of=TODAY, publishable=True,
                            comparable_price=10.0)
    out = choose(None, publishable, today=TODAY)
    assert out["value"] is None and out["quarantined"] is True
    assert out["publishable"] is False
    assert "plausibility_explicit_review_required" in out["publication_blockers"]
    # Tesis publicada extrema sin aviso en su basis: aviso calculado igual.
    thesis = Candidate(value=1000.0, as_of=TODAY, publishable=True,
                       thesis_version=1, comparable_price=10.0)
    out = choose(thesis, None, today=TODAY)
    assert out["plausibility_warning"]["ratio_to_price"] == 100.0


def test_unpublished_thesis_downgrades_engine_to_indicative():
    # Sin tesis publicada pero con v78 sin publicar: el motor final no
    # se sirve como valor justo publicable ni con margen decisorio.
    engine = Candidate(value=15.63, as_of=TODAY, publishable=True)
    out = choose(None, engine, today=TODAY, unpublished_thesis_version=78)
    assert out["value"] == 15.63
    assert out["source"] == "motor_orientativo"
    assert out["publishable"] is False
    assert "thesis_not_published" in out["publication_blockers"]
    assert "sin tesis publicada (v78 sin publicar)" in out["label"]
    assert "ninguna tesis publicada" in out["reason"]
    assert out["thesis_state"] == {
        "published_version": None, "unpublished_version": 78,
    }


def test_no_unpublished_thesis_keeps_publishable_engine():
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(None, engine, today=TODAY)
    assert (out["source"], out["publishable"]) == ("motor", True)


def test_published_thesis_unaffected_by_newer_draft():
    thesis = Candidate(value=100.0, as_of=TODAY, thesis_version=7)
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(thesis, engine, today=TODAY, unpublished_thesis_version=8)
    assert (out["source"], out["value"], out["publishable"]) == ("tesis", 100.0, True)
