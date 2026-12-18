"""Severidad significativa y pliegue de estado periódico/sistema.

Re-test 2026-12-18 sobre main-308a2adc: bandeja con ~2.211 eventos y
severidad inflada. Causas generales que quedaban tras el pliegue de
niveles y la caducidad de baja/info:

- Cada edición de un periódico (digest/briefing), cada recordatorio y
  cada repetición de un watchdog creaba un abierto nuevo: el total era
  el historial de envíos/estados, no el estado vigente.
- El estado del sistema (cola/fuente/conexión) nacía «high» y competía
  en la bandeja de inversión con hechos de tesis.
- «critical» podía heredarse de la materialidad sin lado adverso
  confirmado, y el productor de revisiones conocía la dirección pero
  no la pasaba a la alerta, así que el triaje no podía caparla.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_triage import TriageRow, triage
from app.services.review_alert_service import alert_severity

NOW = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)


def _row(row_id, *, days_ago=0, **overrides):
    at = NOW - timedelta(days=days_ago)
    base = dict(
        id=row_id, severity="medium", status="open",
        alert_type="daily_digest", title=f"Resumen {row_id}",
        triggered_at=at, created_at=at,
    )
    base.update(overrides)
    return TriageRow(**base)


def test_periodico_se_pliega_y_manda_la_edicion_vigente():
    rows = triage([
        _row(1, days_ago=3),
        _row(2, days_ago=1, severity="high"),
        _row(3, days_ago=0, severity="low"),
        # Otro periódico es otro estado, no la misma edición.
        _row(4, days_ago=0, alert_type="session_briefing"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert set(by_id) == {3, 4}
    assert by_id[3].grouped_count == 2
    assert by_id[3].effective_severity == "low"


def test_recordatorio_por_empresa_se_pliega_sin_mezclar_empresas():
    rows = triage([
        _row(1, days_ago=5, alert_type="earnings_reminder",
             company_id=7, ticker="NVDA"),
        _row(2, days_ago=1, alert_type="earnings_reminder",
             company_id=7, ticker="NVDA.MC"),
        _row(3, days_ago=1, alert_type="earnings_reminder",
             company_id=8, ticker="ASTS"),
    ], NOW)
    assert {row.id for row in rows} == {2, 3}


def test_estado_del_sistema_se_pliega_y_nunca_es_alta():
    rows = triage([
        _row(1, days_ago=2, alert_type="queue_stuck", severity="high"),
        _row(2, days_ago=0, alert_type="queue_stuck", severity="high"),
        _row(3, days_ago=0, alert_type="source_health", severity="critical"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert set(by_id) == {2, 3}
    assert by_id[2].grouped_count == 1
    assert by_id[2].effective_severity == "medium"
    assert by_id[3].effective_severity == "medium"


def _news(row_id, **overrides):
    base = dict(
        alert_type="tracked_news", company_id=7, ticker="NVDA",
        headline="NVDA anuncia un acuerdo estratégico con un cliente",
        source_url="https://example.com/acuerdo",
        event_date=NOW, severity="critical",
    )
    base.update(overrides)
    return _row(row_id, **base)


def test_critica_sin_lado_adverso_confirmado_baja_a_alta():
    rows = triage([
        _news(1),  # dirección desconocida: materialidad no es crítica
        _news(2, company_id=8, ticker="ASTS", impact_direction="negative",
              headline="NVDA pierde un contrato clave con un cliente",
              source_url="https://example.com/contrato"),
        _news(3, company_id=9, ticker="META", headline="NVDA cuts guidance for the full year",
              source_url="https://example.com/guidance"),
        _news(4, company_id=10, ticker="MSFT", impact_direction="neutral",
              headline="NVDA confirma sus previsiones anuales",
              source_url="https://example.com/previsiones"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert by_id[1].effective_severity == "high"
    assert by_id[2].effective_severity == "critical"
    assert by_id[3].effective_severity == "critical"
    assert by_id[4].effective_severity == "medium"


def test_severidad_del_aviso_no_hereda_alta_de_un_hecho_neutro():
    assert alert_severity(9, "negative") == "critical"
    assert alert_severity(8, "negative") == "high"
    assert alert_severity(9, "neutral") == "medium"
    assert alert_severity(9, "positive") == "high"
    assert alert_severity(5, "neutral") == "medium"
    assert alert_severity(3, "negative") == "low"


def test_titular_adverso_grave_sigue_critica():
    # Espejo backend de los casos de triggered-groups: previsión en
    # singular y hecho grave (dimisión/investigación/retirada) confirman
    # el lado adverso; un titular verificado sin dirección, no.
    rows = triage([
        _news(1, headline="NVIDIA recorta su previsión anual"),
        _news(2, company_id=8, ticker="SAN",
              headline="Santander nombra consejero delegado tras la dimisión del anterior",
              source_url="https://example.com/dimision"),
        _news(3, company_id=9, ticker="SAN",
              headline="Santander, investigada por fraude en la venta de productos",
              source_url="https://example.com/fraude"),
        _news(4, company_id=10, ticker="SAN",
              headline="Santander retrasa el lanzamiento y retira el producto del mercado",
              source_url="https://example.com/retira"),
        _news(5, company_id=11, ticker="META",
              headline="Company chief executive dies after a long illness",
              source_url="https://example.com/ceo"),
        _news(6, company_id=12, ticker="MSFT",
              headline="Titular real verificable sin dirección",
              source_url="https://example.com/neutro"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert [by_id[i].effective_severity for i in range(1, 6)] == ["critical"] * 5
    assert by_id[6].effective_severity == "high"
