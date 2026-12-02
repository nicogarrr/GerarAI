"""#6303 (solo tests): próximo informe periódico a ~90 días, con saltos de ciclos y tope de 180 días."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services.thesis_service import ThesisService

TODAY = date(2026, 12, 2)
nxt = ThesisService._filing_cadence_next


def d(days: int) -> date:
    return TODAY + timedelta(days=days)


def test_empty_gives_none():
    assert nxt([], TODAY) is None


def test_one_cycle_after_the_latest_report():
    assert nxt([d(-30)], TODAY) == d(60)


def test_uses_the_latest_date_regardless_of_order_and_ignores_none():
    assert nxt([d(-310), None, d(-30), d(-200)], TODAY) == d(60)


@pytest.mark.parametrize(
    "latest,expected",
    [
        (-90, 90),    # +90 = hoy: no es futuro, salta un ciclo
        (-91, 89),    # +90 = ayer ... salta un ciclo
        (-250, 20),   # tres ciclos (con paso 60 daria +50)
        (-400, 50),
        (-700, 20),
        (-800, 10),   # justo el limite de 8 saltos
    ],
)
def test_skips_whole_cycles_of_90_days_when_the_last_report_is_old(latest, expected):
    assert nxt([d(latest)], TODAY) == d(expected)
    assert (nxt([d(latest)], TODAY) - d(latest)).days % 90 == 0


def test_next_report_is_never_in_the_past_or_today_within_the_loop_limit():
    for latest in range(-800, 0, 7):
        result = nxt([d(latest)], TODAY)
        assert result is not None and result > TODAY


@pytest.mark.parametrize("latest,expected", [(90, 180), (89, 179), (0, 90)])
def test_up_to_180_days_ahead_is_returned(latest, expected):
    assert nxt([d(latest)], TODAY) == d(expected)


@pytest.mark.parametrize("latest", [91, 100, 200, 400])
def test_more_than_180_days_ahead_is_none(latest):
    assert nxt([d(latest)], TODAY) is None
