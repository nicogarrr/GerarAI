"""Valor justo único: una sola precedencia para watchlist, inicio y screener."""
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import valuation as valuation_routes
from app.api.routes import watchlist
from app.models.entities import (
    Base,
    Company,
    ThesisVersion,
    ValuationModel,
    ValuationOutput,
)
from app.services import fair_value_service as fvs
from app.services.fair_value_service import Candidate, choose

TODAY = date(2026, 10, 27)


def test_fresh_thesis_wins_over_publishable_engine():
    thesis = Candidate(value=150.0, as_of=TODAY - timedelta(days=30), thesis_version=3)
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(thesis, engine, today=TODAY)
    assert out["value"] == 150.0
    assert out["source"] == "tesis"
    assert out["label"] == "Tesis publicada v3"
    assert out["publishable"] is True
    assert out["stale"] is False
    assert out["rule"] == "tesis_vigente"


def test_publishable_engine_wins_over_stale_thesis():
    thesis = Candidate(value=150.0, as_of=TODAY - timedelta(days=181), thesis_version=1)
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    out = choose(thesis, engine, today=TODAY)
    assert (out["value"], out["source"], out["label"]) == (90.0, "motor", "Motor de valoración")
    assert out["as_of"] == TODAY.isoformat()


def test_stale_thesis_wins_over_orientative_engine_and_says_so():
    thesis = Candidate(value=150.0, as_of=TODAY - timedelta(days=400), thesis_version=2)
    engine = Candidate(value=90.0, as_of=TODAY, publishable=False)
    out = choose(thesis, engine, today=TODAY)
    assert out["source"] == "tesis"
    assert out["stale"] is True
    assert out["label"] == "Tesis publicada v2 (antigua)"


def test_thesis_without_date_counts_as_stale():
    thesis = Candidate(value=150.0, as_of=None, thesis_version=2)
    engine = Candidate(value=90.0, as_of=TODAY, publishable=True)
    assert choose(thesis, engine, today=TODAY)["source"] == "motor"


def test_orientative_engine_is_labelled_and_not_publishable():
    out = choose(None, Candidate(value=42.5, as_of=TODAY, publishable=False), today=TODAY)
    assert out["source"] == "motor_orientativo"
    assert out["label"] == "Motor de valoración (orientativo)"
    assert out["publishable"] is False


def test_nothing_means_no_value_never_invented():
    out = choose(None, None, today=TODAY)
    assert out["value"] is None and out["source"] is None
    assert out["label"] == "Sin valor justo"


def test_canonical_label_says_expected_for_thesis_and_engine():
    """La etiqueta canónica dice qué cifra es el valor, venga de donde venga:
    ficha, cartera y memo leen la misma. Antes la tesis no lo decía."""
    thesis = Candidate(
        value=160.0, as_of=TODAY, thesis_version=3,
        base_value=150.0, expected_value=160.0,
    )
    out = choose(thesis, None, today=TODAY)
    assert out["label"] == "Tesis publicada v3 · valor esperado"
    engine = Candidate(
        value=160.0, as_of=TODAY, publishable=True,
        base_value=150.0, expected_value=160.0,
    )
    out = choose(None, engine, today=TODAY)
    assert out["label"] == "Motor de valoración · valor esperado"


def test_canonical_label_says_base_when_value_fell_back_to_base():
    """Sin esperado publicable el valor cae al escenario base y la etiqueta
    lo dice: nunca «valor esperado» para una cifra base, en ninguna fuente."""
    thesis = Candidate(
        value=150.0, as_of=TODAY - timedelta(days=400), thesis_version=2,
        base_value=150.0, expected_value=None,
    )
    out = choose(thesis, None, today=TODAY)
    assert out["label"] == "Tesis publicada v2 (antigua) · escenario base"
    engine = Candidate(
        value=150.0, as_of=TODAY, publishable=False,
        base_value=150.0, expected_value=None,
    )
    out = choose(None, engine, today=TODAY)
    assert out["label"] == "Motor de valoración (orientativo) · escenario base"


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
    from app.models import FundamentalModelVersion

    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="test", algorithm_version="test",
        framework_key="dcf", horizon_years=10, status="ok", publishable=True,
        input_fingerprint="input", forecast_fingerprint="forecast",
        market_snapshot_fingerprint="market", valuation_snapshot_fingerprint="valuation",
    ))


def _engine_output(db, company, *, status, expected, version=1, when=None, units=True):
    model = ValuationModel(company_id=company.id, model_type="dcf", version=version,
                           status=status, calculation_trace={})
    if when is not None:
        model.created_at = when
    db.add(model)
    db.flush()
    payload = {"expected_value": expected, "base_value": expected}
    if units:
        # Lo que declara el motor real: divisa y base por acción verificadas.
        payload.update({"value_currency": "USD", "value_per_share_basis": "ordinary_share"})
    db.add(ValuationOutput(valuation_model_id=model.id, scenario="base",
                           value_per_share=expected, output_payload=payload))
    db.flush()


def test_batch_uses_latest_persisted_engine_when_there_is_no_thesis(db):
    company = _company(db, "ENGONLY")
    _engine_output(db, company, status="final", expected=80.0, version=1)
    _engine_output(db, company, status="draft", expected=95.0, version=2)
    db.commit()
    out = fvs.resolve_fair_values(db, [company])[company.id]
    # La última versión manda; es borrador, así que se declara orientativa.
    assert out["value"] == 95.0
    assert out["source"] == "motor_orientativo"
    assert out["ticker"] == "ENGONLY"


def test_batch_endpoint_and_watchlist_agree(db, monkeypatch):
    with_thesis = _company(db, "WITHTH")
    db.add(ThesisVersion(company_id=with_thesis.id, version=4, status="published",
                         expected_value=150, thesis_markdown="t", executive_summary="s",
                         valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"}))
    _publishable_model(db, with_thesis)
    _engine_output(db, with_thesis, status="final", expected=60.0)
    engine_only = _company(db, "ONLYENG")
    _engine_output(db, engine_only, status="final", expected=70.0)
    db.commit()

    batch = valuation_routes.fair_values(tickers="withth,ONLYENG,NOPE", db=db)
    assert set(batch["items"]) == {"WITHTH", "ONLYENG"}
    assert batch["items"]["WITHTH"]["source"] == "tesis"
    assert batch["items"]["WITHTH"]["value"] == 150.0
    assert batch["items"]["ONLYENG"]["source"] == "motor"
    assert "Tesis publicada" in batch["precedence"]

    monitor = watchlist.watchlist_monitor(tickers="WITHTH,ONLYENG", db=db)
    for ticker in ("WITHTH", "ONLYENG"):
        row = monitor["items"][ticker]
        assert row["fair_value"] == batch["items"][ticker]["value"]
        assert row["fair_value_source"] == batch["items"][ticker]["source"]
        assert row["fair_value_label"] == batch["items"][ticker]["label"]
    assert monitor["items"]["ONLYENG"]["fair_value_thesis_version"] is None


def test_single_ticker_computes_engine_live_only_when_thesis_is_not_enough(db, monkeypatch):
    company = _company(db, "LIVE")
    db.commit()
    calls = []

    class FakeValuation:
        def value_company(self, _db, _company):
            calls.append(_company.ticker)
            return {"expected_value": 120.0, "publishable": True, "value_currency": "USD",
                    "value_per_share_basis": "ordinary_share"}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", FakeValuation)
    out = valuation_routes.fair_value("live", db=db)
    assert (out["value"], out["source"]) == (120.0, "motor")
    assert calls == ["LIVE"]

    _publishable_model(db, company)
    db.add(ThesisVersion(company_id=company.id, version=1, status="published",
                         expected_value=200, thesis_markdown="t", executive_summary="s",
                         valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"}))
    db.commit()
    calls.clear()
    # La lectura live se cachea 15 min en Redis (d1f2578): sin borrar la entrada,
    # la segunda llamada serviria el motor cacheado y no veria la tesis nueva.
    # Es el mismo borde que el fixture autouse hace entre tests; sin Redis, no-op.
    from tests.conftest import reset_shared_redis_dedup_state

    reset_shared_redis_dedup_state()
    out = valuation_routes.fair_value("LIVE", db=db)
    assert (out["value"], out["source"]) == (200.0, "tesis")
    assert calls == []  # tesis vigente: el motor no se paga


def test_live_engine_value_is_dated_by_its_price_not_by_today(db, monkeypatch):
    """Precio guardado del 20-nov: la lectura no se etiqueta «de hoy»."""
    company = _company(db, "MSFTX")
    db.commit()
    price_date = TODAY - timedelta(days=24)

    class StalePriceValuation:
        def value_company(self, _db, _company):
            return {"expected_value": 120.0, "publishable": True, "value_currency": "USD",
                    "value_per_share_basis": "ordinary_share",
                    "trace": {"price_as_of": price_date.isoformat()}}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", StalePriceValuation)
    out = fvs.resolve_fair_value(db, company, live=True, today=TODAY)
    assert out["value"] == 120.0 and out["source"] == "motor"
    assert out["as_of"] == price_date.isoformat()


def test_single_ticker_engine_failure_degrades_to_no_value(db, monkeypatch):
    _company(db, "BROKEN")
    db.commit()

    class Boom:
        def value_company(self, *_args):
            raise RuntimeError("motor caído")

    monkeypatch.setattr("app.services.valuation_service.ValuationService", Boom)
    out = valuation_routes.fair_value("BROKEN", db=db)
    assert out["value"] is None and out["source"] is None


def test_stale_thesis_is_dated_from_its_last_update(db):
    company = _company(db, "OLDTH")
    old = datetime.now(UTC) - timedelta(days=400)
    db.add(ThesisVersion(company_id=company.id, version=1, status="published",
                         expected_value=150, thesis_markdown="t", executive_summary="s",
                         valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"},
                         created_at=old, updated_at=old))
    _engine_output(db, company, status="final", expected=99.0)
    db.commit()
    out = fvs.resolve_fair_values(db, [company])[company.id]
    assert out["source"] == "motor"
    assert out["value"] == 99.0



# --- ADR: el valor justo se compara con el precio del ADR (base ADR) ---------
# Cálculo independiente: ordinaria 10, ratio 8 ordinarias por ADR -> 80 por ADR.


def _adr_engine_output(db, company, *, listed):
    model = ValuationModel(company_id=company.id, model_type="dcf", version=1,
                           status="final", calculation_trace={})
    db.add(model)
    db.flush()
    payload = {"expected_value": 10.0, "base_value": 10.0, "adr_ratio": 8.0,
               "value_per_share_basis": "ordinary_share", "value_currency": "USD"}
    if listed:
        payload["listed_share_values"] = {"base": 80.0, "expected": 80.0}
    db.add(ValuationOutput(valuation_model_id=model.id, scenario="base",
                           value_per_share=10.0, output_payload=payload))
    db.flush()


def test_adr_persisted_engine_value_is_per_adr_not_per_ordinary(db):
    company = _company(db, "ADRX")
    company.factor_tags = ["adr:8"]  # listado ADR real: base verificable
    _adr_engine_output(db, company, listed=True)
    db.commit()
    out = fvs.resolve_fair_values(db, [company])[company.id]
    assert out["value"] == 80.0


def test_adr_engine_without_listed_values_is_not_comparable(db):
    company = _company(db, "ADRY")
    _adr_engine_output(db, company, listed=False)
    db.commit()
    out = fvs.resolve_fair_values(db, [company])[company.id]
    assert out["value"] is None


def test_adr_thesis_value_uses_listed_share_basis(db):
    company = _company(db, "ADRT")
    db.add(ThesisVersion(company_id=company.id, version=1, status="published",
                         expected_value=10, thesis_markdown="t", executive_summary="s",
                         valuation_basis={"adr_ratio": 8.0, "value_per_share_basis": "ordinary_share",
                                          "listed_share_values": {"base": 80.0, "expected": 80.0}}))
    _publishable_model(db, company)
    db.commit()
    thesis = fvs.thesis_candidates(db, [company.id]).get(company.id)
    assert thesis is not None and thesis.value == 80.0


def test_adr_live_engine_value_is_per_adr(db, monkeypatch):
    from app.services import valuation_service

    company = _company(db, "ADRL")
    company.factor_tags = ["adr:8"]
    db.commit()
    monkeypatch.setattr(valuation_service.ValuationService, "value_company",
                        lambda self, db, company: {"expected_value": 10.0, "adr_ratio": 8.0,
                                                   "publishable": True, "value_currency": "USD",
                                                   "value_per_share_basis": "ordinary_share",
                                                   "listed_share_values": {"expected": 80.0}})
    out = fvs.resolve_fair_value(db, company, live=True)
    assert out["value"] == 80.0


# --- Propuesta (b): insufficient_data y borradores orientativos caducos -----


def _insufficient_model(db, company, *, version, missing=("revenue", "fcf"), when=None):
    model = ValuationModel(
        company_id=company.id,
        model_type="dcf",
        version=version,
        status="insufficient_data",
        calculation_trace={
            "missing_inputs": list(missing),
            "reason": "snapshot incompleto",
        },
    )
    if when is not None:
        model.created_at = when
    db.add(model)
    db.flush()


def test_choose_orientative_engine_older_than_180_days_is_not_served():
    engine = Candidate(value=42.5, as_of=TODAY - timedelta(days=200), publishable=False)
    out = choose(None, engine, today=TODAY)
    assert out["value"] is None and out["source"] is None
    assert out["label"] == "Sin valor justo"
    assert "borrador orientativo" in out["reason"]
    assert out["missing_inputs"] == []


def test_choose_stale_draft_reason_has_accents_and_readable_engine_block_date():
    """«de hace 200 dias» sin tilde y «del 2026-10-20» en ISO: texto visible."""
    engine = Candidate(value=42.5, as_of=TODAY - timedelta(days=200), publishable=False)
    assert "de hace 200 días (> 180)" in choose(None, engine, today=TODAY)["reason"]

    model = ValuationModel(company_id=1, status="insufficient_data", calculation_trace={"reason": "x"})
    model.created_at = datetime(2026, 10, 20, 9, 0)
    assert fvs._engine_block(model).reason == "La última valoración del motor del 20 oct 2026 no dio cifra: x."


def test_choose_orientative_engine_without_date_is_not_served():
    engine = Candidate(value=42.5, as_of=None, publishable=False)
    out = choose(None, engine, today=TODAY)
    assert out["value"] is None
    assert "sin fecha" in out["reason"]


def test_choose_engine_block_reason_reaches_the_no_value_reading():
    from app.services.fair_value_service import EngineBlock

    block = EngineBlock(
        kind="insufficient_data",
        reason="La última valoración del motor no dio cifra: faltan revenue, fcf.",
        missing_inputs=("revenue", "fcf"),
        as_of=TODAY,
    )
    out = choose(None, None, today=TODAY, engine_block=block)
    assert out["value"] is None
    assert out["reason"] == block.reason
    assert out["missing_inputs"] == ["revenue", "fcf"]


def test_choose_publishable_engine_does_not_expire():
    engine = Candidate(value=90.0, as_of=TODAY - timedelta(days=400), publishable=True)
    out = choose(None, engine, today=TODAY)
    assert out["value"] == 90.0 and out["source"] == "motor"


def test_latest_insufficient_data_hides_an_older_draft_number(db):
    company = _company(db, "RKLBX")
    _engine_output(db, company, status="draft", expected=95.0, version=1)
    _insufficient_model(db, company, version=2, missing=("revenue", "shares_diluted", "fcf"))
    db.commit()
    out = fvs.resolve_fair_values(db, [company], today=TODAY)[company.id]
    assert out["value"] is None and out["source"] is None
    assert out["label"] == "Sin valor justo"
    assert "revenue" in out["reason"] and "shares_diluted" in out["reason"]
    assert out["missing_inputs"] == ["revenue", "shares_diluted", "fcf"]


def test_latest_insufficient_data_also_hides_an_older_final(db):
    company = _company(db, "ASTSX")
    _engine_output(db, company, status="final", expected=80.0, version=1)
    _insufficient_model(db, company, version=2, missing=("net_debt",))
    db.commit()
    out = fvs.resolve_fair_values(db, [company], today=TODAY)[company.id]
    assert out["value"] is None
    assert "net_debt" in out["reason"]


def test_stale_persisted_draft_is_not_served_in_batch(db):
    company = _company(db, "OLDRFT")
    old = datetime(2026, 4, 10, 12, 0)
    _engine_output(db, company, status="draft", expected=95.0, version=1, when=old)
    db.commit()
    out = fvs.resolve_fair_values(db, [company], today=TODAY)[company.id]
    assert out["value"] is None and out["source"] is None
    assert "borrador orientativo" in out["reason"]


def test_fresh_thesis_wins_over_latest_insufficient_data(db):
    company = _company(db, "THWINS")
    db.add(ThesisVersion(company_id=company.id, version=1, status="published",
                         expected_value=150, thesis_markdown="t", executive_summary="s",
                         valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"}))
    _publishable_model(db, company)
    _insufficient_model(db, company, version=3)
    db.commit()
    out = fvs.resolve_fair_values(db, [company], today=TODAY)[company.id]
    assert out["source"] == "tesis" and out["value"] == 150.0
    assert out["reason"] is None


def test_single_ticker_live_insufficient_data_reports_missing_inputs(db, monkeypatch):
    company = _company(db, "UBERX")
    db.commit()

    class Insufficient:
        def value_company(self, _db, _company):
            return {
                "status": "insufficient_data",
                "publishable": False,
                "expected_value": None,
                "missing_inputs": ["revenue", "shares_diluted", "fcf"],
                "trace": {"reason": "sin hechos SEC ingeridos"},
            }

    monkeypatch.setattr("app.services.valuation_service.ValuationService", Insufficient)
    out = fvs.resolve_fair_value(db, company, live=True, today=TODAY)
    assert out["value"] is None and out["source"] is None
    assert "revenue" in out["reason"] and "fcf" in out["reason"]
    assert out["missing_inputs"] == ["revenue", "shares_diluted", "fcf"]


def test_watchlist_monitor_exposes_fair_value_reason(db, monkeypatch):
    company = _company(db, "NOVAL")
    _insufficient_model(db, company, version=1, missing=("revenue",))
    db.commit()

    monitor = watchlist.watchlist_monitor(tickers="NOVAL", db=db)
    row = monitor["items"]["NOVAL"]
    assert row["fair_value"] is None
    assert row["fair_value_source"] is None
    assert "revenue" in row["fair_value_reason"]


def test_insufficient_model_without_trace_details_uses_generic_reason(db):
    company = _company(db, "NOTRACE")
    model = ValuationModel(company_id=company.id, model_type="dcf", version=1,
                           status="insufficient_data", calculation_trace={})
    db.add(model)
    db.commit()
    out = fvs.resolve_fair_values(db, [company], today=TODAY)[company.id]
    assert out["value"] is None
    assert "no pudo calcular un valor" in out["reason"]
    assert out["missing_inputs"] == []


def test_persisted_engine_candidates_keeps_its_previous_contract(db):
    company = _company(db, "COMPAT")
    _engine_output(db, company, status="final", expected=80.0, version=1)
    db.commit()
    candidates = fvs.persisted_engine_candidates(db, [company.id])
    assert candidates[company.id].value == 80.0


def test_single_ticker_non_live_reads_persisted_block(db):
    company = _company(db, "NOLIVE")
    _engine_output(db, company, status="draft", expected=95.0, version=1)
    _insufficient_model(db, company, version=2, missing=("revenue",))
    db.commit()
    out = fvs.resolve_fair_value(db, company, live=False, today=TODAY)
    assert out["value"] is None
    assert "revenue" in out["reason"]


@pytest.mark.parametrize('source_currency,wanted', [('EUR', 'EUR'), (None, None), ('GBp', None)])
def test_persisted_engine_candidate_never_copies_company_currency(db, source_currency, wanted):
    company = _company(db, 'BABA')  # master USD; ADR represents eight ordinary shares
    model = ValuationModel(company_id=company.id, model_type='dcf', version=1,
                           status='final', calculation_trace={})
    db.add(model)
    db.flush()
    db.add(ValuationOutput(valuation_model_id=model.id, scenario='base', value_per_share=12,
                           output_payload={'expected_value': 12, 'adr_ratio': 8,
                                           'listed_share_values': {'expected': 96},
                                           'value_per_share_basis': 'ordinary_share',
                                           'value_currency': source_currency}))
    db.commit()
    # A21: UNA sola lectura canónica en lotes, individual y decision_units.
    batch = fvs.resolve_fair_values(db, [company])[company.id]
    assert batch == fvs.resolve_fair_value(db, company, live=False)
    assert batch == fvs.resolve_fair_value(db, company, live=False, decision_units=True)
    assert batch['value'] == (96 if wanted else None)
    assert batch['currency'] == wanted
    assert batch['share_basis'] == ('adr' if wanted else None)


def test_legacy_adr_record_without_a_ratio_cannot_return_ordinary_value_as_canonical(db):
    company = _company(db, 'BABA')
    _engine_output(db, company, status='final', expected=12, units=False)
    db.commit()
    # A21: sin unidades verificadas ningún consumidor sirve el valor por
    # ordinaria como valor justo del ADR (antes lotes/Vistazo sí: 12).
    for reading in (fvs.resolve_fair_values(db, [company])[company.id],
                    fvs.resolve_fair_value(db, company, live=False),
                    fvs.resolve_fair_value(db, company, live=False, decision_units=True)):
        assert reading['value'] is None
        assert reading['share_basis'] is None
        assert reading['currency'] is None
        assert 'no está verificada' in reading['reason']


def test_batch_live_missing_derives_labelled_value_only_when_asked(db, monkeypatch):
    """Cartera 1/7: el lote solo servía lo persistido. Con live_missing se
    deriva en vivo, etiquetado, hasta el límite; sin pedirlo, no se calcula."""
    missing_a = _company(db, "MISS1")
    missing_b = _company(db, "MISS2")
    db.commit()
    calls = []

    class FakeValuation:
        def value_company(self, _db, company):
            calls.append(company.ticker)
            return {"expected_value": 42.0, "publishable": False,
                    "value_currency": "USD", "value_per_share_basis": "ordinary_share"}

    monkeypatch.setattr("app.services.valuation_service.ValuationService", FakeValuation)

    plain = fvs.resolve_fair_values(db, [missing_a, missing_b])
    assert plain[missing_a.id]["value"] is None
    assert calls == []

    derived = fvs.resolve_fair_values(
        db, [missing_a, missing_b], live_missing_limit=1)
    assert derived[missing_a.id]["value"] == 42.0
    # Derivado, no promocionado: orientativo y no publicable.
    assert derived[missing_a.id]["source"] == "motor_orientativo"
    assert derived[missing_a.id]["publishable"] is False
    # El límite manda: la segunda ausencia queda declarada, sin derivar.
    assert derived[missing_b.id]["value"] is None
    assert calls == ["MISS1"]
