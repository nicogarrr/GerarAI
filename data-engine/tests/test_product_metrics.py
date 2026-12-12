"""Medicion de recurrencia: definiciones exactas y minimizacion RGPD."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.services.product_metrics import EventRow, actor_key, summarize, validate_event

TODAY = date(2026, 12, 12)


def _row(actor: str, event: str, days_ago: int, hour: int = 10) -> EventRow:
    day = TODAY - timedelta(days=days_ago)
    return EventRow(actor, event, datetime(day.year, day.month, day.day, hour, tzinfo=UTC))


def test_allowlist_rechaza_texto_libre_y_eventos_desconocidos():
    assert validate_event("app_opened", {"surface": "inicio"}) == {"surface": "inicio"}
    with pytest.raises(ValueError):
        validate_event("page_view", {})
    with pytest.raises(ValueError):
        validate_event("cerebro_question_asked", {"question": "¿compro AAPL?"})
    with pytest.raises(ValueError):
        validate_event("app_opened", {"surface": "https://ejemplo.com/?q=secreto"})


def test_actor_seudonimizado():
    key = actor_key("user-123")
    assert "user-123" not in key and len(key) == 32
    assert key == actor_key("user-123") != actor_key("user-124")


def test_dau_wau_mau_y_recurrencia():
    rows = [
        _row("a", "app_opened", 0), _row("a", "app_opened", 1), _row("a", "app_opened", 3),
        _row("a", "app_opened", 10), _row("a", "app_opened", 20),
        _row("b", "app_opened", 0),
        _row("c", "app_opened", 5),
        _row("d", "app_opened", 40),  # fuera de MAU
    ]
    out = summarize(rows, today=TODAY)
    assert (out["dau"], out["wau"], out["mau"]) == (2, 3, 3)
    assert out["stickiness_dau_mau"] == round(2 / 3, 4)
    assert out["recurrent_2plus_days_7d"] == 1  # solo a
    assert out["recurrent_4plus_days_30d"] == 1


def test_activacion_exige_cartera_y_tesis():
    rows = [
        _row("a", "account_created", 10),
        _row("a", "portfolio_reconciled", 9),
        _row("a", "thesis_published", 7),
        _row("b", "portfolio_reconciled", 2),  # sin tesis: no activado
    ]
    out = summarize(rows, today=TODAY)
    assert out["activation"]["funnel_first_time"] == {
        "portfolio_reconciled": 2, "thesis_published": 1,
    }
    assert out["activation"]["activated"] == 1
    assert out["activation"]["median_days_to_activate"] == 3  # dia -10 -> -7


def test_retencion_excluye_cohortes_inmaduras():
    rows = [
        _row("viejo", "account_created", 40), _row("viejo", "app_opened", 39),
        _row("viejo", "app_opened", 33), _row("viejo", "app_opened", 10),
        _row("nuevo", "account_created", 3), _row("nuevo", "app_opened", 2),
    ]
    out = summarize(rows, today=TODAY)
    assert out["retention"]["d1"] == {"eligible": 2, "retained": 2, "rate": 1.0}
    # d7/d30: solo la cohorte de hace 40 dias es elegible.
    assert out["retention"]["d7"] == {"eligible": 1, "retained": 1, "rate": 1.0}
    assert out["retention"]["d30"] == {"eligible": 1, "retained": 1, "rate": 1.0}
    assert out["cohorts"][(TODAY - timedelta(days=3)).isoformat()]["d30"] is None


def test_dia_local_madrid_no_utc():
    # 23:30 UTC en invierno = 00:30 del dia siguiente en Madrid.
    rows = [EventRow("a", "app_opened", datetime(2026, 12, 11, 23, 30, tzinfo=UTC))]
    assert summarize(rows, today=TODAY)["dau"] == 1
