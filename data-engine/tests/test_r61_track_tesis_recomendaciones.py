"""R61: duplicados, extremos, publicable y fallback en track-record,
tesis y recomendaciones. Funciones puras / agregados sin BD."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from types import SimpleNamespace

from app.services import recommendation_history_service as hist
from app.services import thesis_track_record_service as track
from app.services.recommendation_engine import RecommendationInputs, build_recommendation
from app.services.thesis_track_record_service import PriceRow, score_version


def _row(company_id, ticker, version_id, horizons):
    return SimpleNamespace(
        company_id=company_id,
        ticker=ticker,
        thesis_version_id=version_id,
        thesis_published_at=datetime(2026, 1, 5, tzinfo=UTC),
        horizons=horizons,
    )


def test_track_duplicados_misma_empresa_y_horizonte_cuentan_una_vez():
    horizon = {"horizon": "6M", "status": "matured", "direction_hit": True,
               "abs_error": 0.1, "signed_error": 0.1, "touched": True}
    rows = [
        _row(1, "asts", 10, [horizon, dict(horizon)]),
        _row(2, "ASTS", 11, [dict(horizon)]),
    ]
    samples = track._daily_samples(rows)
    assert len(samples["6M"]) == 1


def test_track_extremos_no_envenenan_resumen_ni_calibracion():
    summary = track._summary([
        {"direction_hit": "false", "abs_error": math.inf, "signed_error": -2.5,
         "touched": "yes"},
        {"direction_hit": True, "abs_error": 0.2, "signed_error": 0.2, "touched": True},
    ])
    assert summary["hits"] == 1
    assert summary["hit_rate"] == 1.0
    assert summary["median_abs_error"] == 0.2
    assert summary["median_signed_error"] == 0.2
    assert summary["touched_rate"] == 0.5
    buckets = track.calibration_buckets([
        {"expected_return": math.nan, "realized_return": 0.1, "direction_hit": True},
        {"expected_return": 0.2, "realized_return": 0.1, "direction_hit": True},
    ])
    assert sum(b["samples"] for b in buckets) == 2
    assert buckets[-1] == {"bucket": "unscored", "samples": 1}


def test_track_valor_o_precio_infinito_no_puntua():
    prices = [PriceRow(day=date(2026, 1, 5), close=100.0),
              PriceRow(day=date(2026, 7, 5), close=110.0)]
    out = score_version(issue=date(2026, 1, 5), fair_value=math.inf,
                        stored_price=100.0, prices=prices, today=date(2026, 7, 6))
    assert out["entry_status"] == "no_fair_value"
    out = score_version(issue=date(2026, 1, 5), fair_value=120.0,
                        stored_price=100.0,
                        prices=[PriceRow(day=date(2026, 1, 5), close=math.inf), *prices[1:]],
                        today=date(2026, 7, 6))
    assert out["entry_status"] == "no_entry_price"


def test_tesis_no_publicable_no_entra_aunque_este_publicada():
    for status, want in [("draft", "borrador_no_publicable"),
                         ("published", "no_publicable"),
                         ("final", "no_publicable")]:
        version = SimpleNamespace(
            status=status, base_value=120, expected_value=None,
            valuation_basis={"valuation_publishable": False},
        )
        assert track.ineligibility_reason(version) == want


def test_historial_recomendaciones_extremos_y_distintas_por_ticker():
    summary = hist._summary([
        {"company_id": 1, "ticker": "asts", "realized_return": math.inf,
         "excess_return": math.nan},
        {"company_id": 2, "ticker": "ASTS", "realized_return": -2.5,
         "excess_return": 0.1},
        {"company_id": 3, "ticker": "MSFT", "realized_return": 0.2,
         "excess_return": 0.1},
    ])
    assert summary["distinct_companies"] == 2
    assert summary["median_realized_return"] == 0.2
    assert summary["excess_samples"] == 2
    assert summary["excess_distinct_companies"] == 2


def test_motor_duplicados_no_puntuan_y_tope_plausible_viaja():
    rec = build_recommendation(RecommendationInputs(
        ticker="ACME",
        fair_value={"value": 1000, "currency": "EUR", "publishable": True,
                    "stale": False, "as_of": "2026-12-01"},
        price=100, price_currency="EUR",
        screener_matches=["valor", "Valor", "valor", "VALOR"],
        catalysts=[{"id": "earnings"}] * 4,
    ))
    assert rec.score_components["screener"] == 4
    assert rec.score_components["catalizadores"] == 4
    # Fuera de banda 0,2x-5x: el motivo del tope viaja aunque la
    # confianza ya estuviera por debajo de 0,5.
    assert rec.confidence_cap_reason == "fair_value_not_plausible"
    assert rec.verdict != "estudiar"


def test_motor_extremos_no_cuentan_como_bloques_presentes():
    rec = build_recommendation(RecommendationInputs(
        ticker="ACME",
        fair_value={"value": math.inf, "currency": "EUR", "publishable": True,
                    "stale": False},
        price=math.inf, price_currency="EUR",
        analyst_target_mean=math.inf,
        thesis_version=0, thesis_status="published",
    ))
    assert "fair_value" not in rec.confidence_blocks_present
    assert "price" not in rec.confidence_blocks_present
    assert "analysts" not in rec.confidence_blocks_present
    assert "thesis" not in rec.confidence_blocks_present
    assert rec.score_components["tesis"] == 0
