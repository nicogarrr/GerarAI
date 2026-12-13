"""Medicion de recurrencia: definiciones exactas y minimizacion RGPD."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.services.product_metrics import (
    EVENT_PROPS,
    ONBOARDING_STEP_BY_EVENT,
    EventRow,
    actor_key,
    summarize,
    validate_event,
)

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


def test_activacion_en_minutos_objetivo_5():
    base = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
    rows = [
        EventRow("rapido", "account_created", base),
        EventRow("rapido", "portfolio_reconciled", base + timedelta(minutes=2)),
        EventRow("rapido", "thesis_published", base + timedelta(minutes=4)),
        EventRow("rapido", "decision_saved", base + timedelta(minutes=6)),
        EventRow("lento", "account_created", base),
        EventRow("lento", "portfolio_reconciled", base + timedelta(days=2)),
        EventRow("lento", "thesis_published", base + timedelta(days=3)),
    ]
    out = summarize(rows, today=TODAY)
    act = out["activation"]
    assert act["activated"] == 2
    assert act["activated_within_5min"] == 1
    assert act["activated_within_5min_rate"] == 0.5
    assert act["median_minutes_to_activate"] == (4 + 3 * 24 * 60) / 2
    assert out["first_decision"]["actors"] == 1
    assert out["first_decision"]["activated_with_decision_rate"] == 0.5
    assert out["first_decision"]["median_minutes_to_first_decision"] == 6.0


def test_embudo_onboarding_y_retencion_por_activacion():
    rows = [
        _row("a", "account_created", 40),
        EventRow("a", "onboarding_step_completed",
                 datetime(2026, 11, 2, 10, tzinfo=UTC), {"step": "cartera"}),
        EventRow("a", "onboarding_step_completed",
                 datetime(2026, 11, 2, 11, tzinfo=UTC), {"step": "cartera"}),
        EventRow("a", "onboarding_step_completed",
                 datetime(2026, 11, 2, 12, tzinfo=UTC), {"step": "tesis"}),
        _row("a", "portfolio_reconciled", 40),
        _row("a", "thesis_published", 40),
        _row("a", "app_opened", 33),  # D7 de la cohorte de hace 40 dias
        _row("b", "account_created", 40),
        _row("b", "app_opened", 10),  # no activado y no retenido en D7
    ]
    out = summarize(rows, today=TODAY)
    assert out["onboarding_funnel_first_time"]["cartera"] == 1  # no duplica
    assert out["onboarding_funnel_first_time"]["tesis"] == 1
    assert out["onboarding_funnel_first_time"]["alertas"] == 0
    assert out["retention_by_activation"]["activated"]["d7"]["rate"] == 1.0
    assert out["retention_by_activation"]["not_activated"]["d7"]["rate"] == 0.0


def test_pasos_onboarding_derivados_de_acciones_reales():
    # Cada paso del embudo tiene una accion real que lo completa y el
    # paso derivado siempre esta en la allowlist (nunca texto libre).
    assert set(ONBOARDING_STEP_BY_EVENT.values()) == EVENT_PROPS[
        "onboarding_step_completed"
    ]["step"]
    for event, step in ONBOARDING_STEP_BY_EVENT.items():
        assert event in EVENT_PROPS
        assert validate_event("onboarding_step_completed", {"step": step}) == {
            "step": step
        }
    # Sin recursion: el propio evento de paso no deriva otro paso.
    assert "onboarding_step_completed" not in ONBOARDING_STEP_BY_EVENT
