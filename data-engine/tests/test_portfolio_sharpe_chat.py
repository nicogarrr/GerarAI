"""Sharpe de la cartera real en el historial de riesgo: minimo declarado y avisos."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Portfolio, PortfolioDailySnapshot
from app.services.brain_context_tools import (
    SHARPE_EXTREME_DAILY_RETURN,
    SHARPE_MAX_GAP_DAYS,
    portfolio_risk_lines,
)
from app.services.sharpe_inference import MIN_OBSERVATIONS, sharpe_inference

TODAY = date(2026, 12, 3)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _add(db, returns, *, step=1, meta=None, none_at=()):
    portfolio = Portfolio(tenant_id=1, name="Main")
    db.add(portfolio)
    db.flush()
    start = TODAY - timedelta(days=step * len(returns))
    for i, ret in enumerate(returns):
        db.add(
            PortfolioDailySnapshot(
                tenant_id=1,
                portfolio_id=portfolio.id,
                snapshot_date=start + timedelta(days=step * (i + 1)),
                base_currency="EUR",
                positions_value_base=Decimal("1000"),
                cash_value_base=Decimal("0"),
                total_value_base=Decimal("1000"),
                daily_return=None if i in none_at else Decimal(str(ret)),
                pricing_coverage=Decimal("1"),
                metadata_=(meta or {}) if (meta is not None and i in meta.get("rows", ())) else {},
            )
        )
    db.commit()


def _text(db, english=False):
    lines, _ = portfolio_risk_lines(db, 1, today=TODAY, english=english)
    return "\n".join(lines)


def test_below_minimum_is_nd_with_the_count_and_no_point_estimate(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS - 1)]
    _add(db, returns)
    text = _text(db)
    assert (
        f"Sharpe: N/D (solo {MIN_OBSERVATIONS - 1} rentabilidades diarias, mínimo {MIN_OBSERVATIONS})."
        in text
    )
    assert "IC 95" not in text


def test_at_minimum_reports_value_and_interval_matching_the_reference(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns)
    ref = sharpe_inference(returns, frequency="x", periods_per_year=365, risk_free_per_period=0.0)
    assert ref["status"] == "asymptotic_diagnostic"
    text = _text(db)
    sr = f"{ref['sharpe_per_period']:.3f}".replace(".", ",")
    low = f"{ref['confidence_interval'][0]:.3f}".replace(".", ",")
    high = f"{ref['confidence_interval'][1]:.3f}".replace(".", ",")
    assert f"Sharpe por foto diaria {sr} (IC 95 % {low} a {high}" in text
    tstat = f"{ref['t_statistic']:.2f}".replace(".", ",")
    assert f"{high}, t {tstat}, " in text
    assert f"{MIN_OBSERVATIONS} rentabilidades; sin anualizar, tasa libre de riesgo 0 explícita" in text
    assert "no prueba de habilidad" in text


def test_english_text_uses_decimal_point(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns)
    ref = sharpe_inference(returns, frequency="x", periods_per_year=365, risk_free_per_period=0.0)
    text = _text(db, english=True)
    assert f"Sharpe per daily snapshot {ref['sharpe_per_period']:.3f} (95% CI" in text
    lo, hi = ref["confidence_interval"]
    assert f"(95% CI {lo:.3f} to {hi:.3f}, t {ref['t_statistic']:.2f}, " in text
    assert "not annualized" in text and "not proof of skill" in text


def test_english_nd(db):
    _add(db, [0.001, -0.002, 0.003])
    assert "Sharpe: N/A (only 3 daily returns, minimum 60)." in _text(db, english=True)


def test_zero_variance_is_nd_not_zero(db):
    _add(db, [0.001] * MIN_OBSERVATIONS)
    text = _text(db)
    assert "Sharpe: N/D (la serie no varía)." in text


def test_none_returns_are_not_counted_and_are_warned(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS + 3)]
    _add(db, returns, none_at=(5, 6, 7))
    text = _text(db)
    assert f"{MIN_OBSERVATIONS} rentabilidades;" in text
    assert "3 snapshots sin rentabilidad (serie rota o base nueva)" in text


def test_positions_only_snapshots_are_warned(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns, meta={"positions_only": True, "rows": (1, 2)})
    text = _text(db)
    assert "Cautela con el Sharpe:" in text
    assert "2 snapshots reconstruidos solo con posiciones (sin caja ni dividendos)" in text


def test_gaps_over_the_limit_are_warned_and_at_limit_are_not(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns, step=SHARPE_MAX_GAP_DAYS + 1)
    # 60 snapshots separados 6 dias salen de la ventana de 12 meses: solo caben ~60
    text = _text(db)
    assert f"hueco de hasta {SHARPE_MAX_GAP_DAYS + 1} días" in text


def test_gap_equal_to_limit_has_no_warning(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns, step=SHARPE_MAX_GAP_DAYS)
    assert "hueco de hasta" not in _text(db)


def test_clean_daily_series_has_no_caution_line(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns)
    assert "Cautela con el Sharpe" not in _text(db)


def test_existing_history_lines_are_unchanged(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns)
    text = _text(db)
    assert "Histórico de la cartera" in text and "rentabilidad TWR" in text and "caída máxima" in text
    assert "volatilidad anualizada" in text


def test_reconstructed_and_carried_cash_snapshots_are_warned(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    _add(db, returns, meta={"reconstructed": True, "cash_carried_forward": True, "rows": (1, 2, 3)})
    text = _text(db)
    assert "3 snapshots reconstruidos" in text
    assert "caja arrastrada de días anteriores en 3 snapshots" in text


def test_extreme_daily_returns_are_warned_not_dropped(db):
    returns = [0.004 if i % 3 else -0.003 for i in range(MIN_OBSERVATIONS)]
    returns[10] = SHARPE_EXTREME_DAILY_RETURN + 0.01
    returns[11] = -(SHARPE_EXTREME_DAILY_RETURN + 0.01)
    returns[12] = SHARPE_EXTREME_DAILY_RETURN  # en el limite no avisa
    _add(db, returns)
    text = _text(db)
    assert "2 rentabilidades diarias superiores a ±20 % (revisa los datos)" in text
    assert f"{MIN_OBSERVATIONS} rentabilidades;" in text  # no se descartan


PROD_LIKE = [-0.0931, 0.0439, -0.0695, -0.3022, 0.4219, -0.1227, 0.1454, -0.0965, 0.1178]


def test_nd_branch_still_prints_data_quality_warnings_without_any_figure_es(db):
    _add(db, PROD_LIKE, step=1, meta={"reconstructed": True, "rows": (0, 1)})
    text = _text(db)
    assert "Sharpe: N/D (solo 9 rentabilidades diarias, mínimo 60)." in text
    assert "Cautela con el Sharpe:" in text
    assert "2 rentabilidades diarias superiores a ±20 % (revisa los datos)" in text
    assert "2 snapshots reconstruidos" in text
    for forbidden in ("IC 95", "Sharpe por foto diaria", "sin anualizar"):
        assert forbidden not in text


def test_nd_branch_still_prints_data_quality_warnings_without_any_figure_en(db):
    _add(db, PROD_LIKE, step=1, meta={"reconstructed": True, "rows": (0, 1)})
    text = _text(db, english=True)
    assert "Sharpe: N/A (only 9 daily returns, minimum 60)." in text
    assert "Caution on the Sharpe:" in text and "daily returns above ±20% (check the data)" in text
    assert "2 reconstructed snapshots" in text
    for forbidden in ("95% CI", "Sharpe per daily snapshot", "not annualized"):
        assert forbidden not in text


def test_nd_branch_exact_extreme_count(db):
    _add(db, PROD_LIKE)
    assert "2 rentabilidades diarias superiores a ±20 %" in _text(db)


def test_clean_short_series_has_nd_and_no_caution(db):
    _add(db, [0.004 if i % 3 else -0.003 for i in range(10)])
    text = _text(db)
    assert "Sharpe: N/D" in text and "Cautela con el Sharpe" not in text
