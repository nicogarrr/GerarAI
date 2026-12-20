"""Plausibilidad del triaje: badge creíble con miles de abiertas.

Auditoría posterior a la de 2026-12-14 19:02: 4.660 abiertas, badge
«99+» permanente, críticas con título plantilla y extremos de
valoración encabezando la lista. La proyección de lectura
(alert_triage) es la que discrimina; las filas no se reescriben.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_triage import TriageRow, triage

NOW = datetime(2026, 12, 14, 23, 0, tzinfo=UTC)


def _row(id_, **over):
    base = dict(
        id=id_, severity="critical", status="open",
        alert_type="thesis_invalidation",
        title="NVDA: invalidación por control de exportaciones",
        company_id=id_, ticker=f"T{id_}",
        headline="Nvidia confirma restricción de exportaciones a China",
        source_url=f"https://example.com/hecho-{id_}",
        triggered_at=NOW - timedelta(hours=2),
        created_at=NOW - timedelta(hours=2),
    )
    base.update(over)
    return TriageRow(**base)


def _by_id(rows):
    return {r.id: r.effective_severity for r in rows}


def test_titulo_plantilla_no_es_critica_con_titular():
    rows = triage([
        _row(1, alert_type="thesis_change", headline=None,
             title="Revisión necesaria: cambio de tesis"),
        _row(2, alert_type="claim_contradicted", headline=None,
             title="Afirmación clasificada como contradicha"),
        _row(3),  # titular concreto + fuente verificable: crítica
    ], NOW)
    assert _by_id(rows) == {1: "medium", 2: "medium", 3: "critical"}


def test_extremo_valoracion_no_encabeza_y_se_marca():
    rows = triage([
        # PRM en prod: valor 322 frente a cierre 12 (ratio ~27x).
        _row(1, alert_type="valuation_level", valuation_ratio=322 / 12,
             headline=None, title="PRM entra en nivel 4 por valoración"),
        _row(2, alert_type="valuation_level", valuation_ratio=0.1,
             headline=None, title="T2 entra en nivel 4 por valoración"),
        # Dentro de banda sigue siendo oportunidad: medium, no high.
        _row(3, alert_type="valuation_level", valuation_ratio=2.0,
             headline=None, title="T3 entra en nivel 4 por valoración"),
    ], NOW)
    assert _by_id(rows) == {1: "low", 2: "low", 3: "medium"}
    assert {r.id: r.implausible for r in rows} == {1: True, 2: True, 3: False}


def test_oportunidad_nunca_alimenta_el_badge():
    rows = triage([
        _row(1, alert_type="dca_signal", severity="critical"),
        _row(2, alert_type="valuation_level", severity="high"),
        _row(3, alert_type="screener_new_match", severity="high"),
        # La regla explícita del usuario sí puede ser alta.
        _row(4, alert_type="price_below", severity="high", user_rule=True,
             source_url=None, headline=None, title="Precio bajo tu nivel"),
    ], NOW)
    assert _by_id(rows) == {1: "medium", 2: "medium", 3: "medium", 4: "high"}


def test_alta_exige_titular_fuente_y_quincena():
    # Contrato de NOTICIA (la tesis se auto-evidencia desde 2026-12-16 y
    # tiene su propio test en test_alert_triage_news_relevance.py).
    rows = triage([
        _row(1, severity="high", source_url=None, source_name=None,
             alert_type="tracked_news"),
        _row(2, severity="high", headline=None, title="Alerta",
             alert_type="tracked_news"),
        _row(3, severity="high", alert_type="tracked_news",
             triggered_at=NOW - timedelta(days=20),
             created_at=NOW - timedelta(days=20)),
        _row(4, severity="high", alert_type="tracked_news"),
    ], NOW)
    assert _by_id(rows) == {1: "medium", 2: "medium", 3: "medium", 4: "high"}


def test_dedup_insider_mismo_documento():
    url = "https://www.sec.gov/Archives/edgar/data/1/form4.xml"
    # Misma empresa en las tres: el documento repetido se pliega.
    rows = triage([
        _row(1, company_id=7, ticker="NVDA", alert_type="insider_csuite_buy",
             severity="high", source_url=url),
        _row(2, company_id=7, ticker="NVDA", alert_type="insider_big_buy",
             severity="high", source_url=url),
        _row(3, company_id=7, ticker="NVDA", alert_type="insider_cluster_buy",
             severity="high",
             source_url="https://www.sec.gov/Archives/edgar/data/1/otro.xml"),
    ], NOW)
    assert len(rows) == 2
    assert sum(r.grouped_count for r in rows) == 1


def test_maximo_tres_accionables_por_empresa():
    rows = triage([
        _row(i, company_id=7, ticker="NVDA", severity="high",
             source_url=f"https://example.com/hecho-{i}",
             headline=f"Nvidia confirma restricciones de exportación en mercado {i}")
        for i in range(1, 6)
    ], NOW)
    severities = [r.effective_severity for r in rows]
    assert severities.count("high") == 3
    assert severities.count("medium") == 2
    assert len(rows) == 5  # nada se oculta: baja a seguimiento
