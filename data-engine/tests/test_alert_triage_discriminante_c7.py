"""Triaje discriminante (ronda c7): genéricas ES, sindicación y familia.

Sin titular/fuente verificable nunca crítica; la misma historia
sindicada por varios medios es un hecho; noticia e invalidación de
tesis sobre el mismo titular no cuentan dos veces en la campana.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_triage import TriageRow, effective_severity, triage

NOW = datetime(2026, 12, 15, 7, 0, tzinfo=UTC)


def _row(row_id, **overrides):
    base = dict(
        id=row_id,
        severity="critical",
        status="open",
        alert_type="tracked_news",
        title="Noticia sobre NVDA: titular concreto verificable",
        ticker="NVDA",
        headline="NVDA recorta su previsión anual de ingresos",
        source_url="https://example.com/nvda-guidance",
        event_date=NOW - timedelta(hours=2),
        triggered_at=NOW - timedelta(hours=1),
        created_at=NOW - timedelta(hours=1),
    )
    base.update(overrides)
    return TriageRow(**base)


def test_generica_en_espanol_nunca_critica_aunque_traiga_url():
    row = _row(
        1,
        headline="Bolsa hoy: los valores a seguir en la apertura",
        source_url="https://example.com/bolsa-hoy",
    )
    assert effective_severity(row, NOW) == "medium"


def test_explicador_sin_hecho_material_no_es_critica():
    row = _row(
        1,
        headline="Why NVDA stock is rising today",
        source_url="https://example.com/why-nvda",
    )
    assert effective_severity(row, NOW) == "medium"


def test_hecho_material_con_titular_y_fuente_sigue_critica():
    assert effective_severity(_row(1), NOW) == "critical"


def test_sindicacion_mismo_titular_y_dia_un_solo_hecho():
    rows = [
        _row(1, source_url="https://medio-a.example/nvda"),
        _row(2, source_url="https://medio-b.example/copia-nvda"),
        _row(
            3,
            source_url="https://medio-a.example/nvda-vieja",
            event_date=NOW - timedelta(days=5),
            triggered_at=NOW - timedelta(days=5),
            created_at=NOW - timedelta(days=5),
        ),
    ]
    # Las dos copias tienen exactamente el mismo titular y timestamps.
    assert rows[0].headline == rows[1].headline
    assert rows[0].event_date == rows[1].event_date
    assert rows[0].triggered_at == rows[1].triggered_at
    assert rows[0].created_at == rows[1].created_at
    result = triage(list(reversed(rows)), NOW)
    # Un representante por día; la copia antigua baja a alta por el
    # máximo de una crítica por empresa.
    # A igualdad de evidencia y hora, representa la primera copia.
    assert [row.id for row in result] == [1, 3]
    assert result[0].grouped_count == 1


def test_noticia_e_invalidacion_mismo_titular_no_cuentan_dos_veces():
    rows = [
        _row(1),
        _row(
            2,
            alert_type="thesis_invalidation",
            severity="high",
            source_url="https://otro.example/resumen",
        ),
    ]
    result = triage(rows, NOW)
    assert len(result) == 1
    assert result[0].grouped_count == 1
