"""Ruido de alertas: estado automático plegado y caducidad del conteo.

Re-test 2026-12-18: 2.216 hechos abiertos con solo 67 crítica/alta.
Dos causas generales: (1) cada transición/periodo de un aviso de
estado automático (nivel DCA/valoración, entradas de un screener)
creaba un abierto nuevo sin cerrar el anterior; (2) el ruido
informativo baja/info nunca salía del conteo abierto aunque llevara
meses, así que el total era el historial acumulado. El triaje pliega
el estado por identidad (manda el más reciente, copias declaradas) y
saca del conteo lo caducado según la política de poda segura, sin
tocar reglas del usuario, precio ni tesis.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_backlog import backlog_summary
from app.services.alert_triage import TriageRow, is_stale_noise, triage

NOW = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)


def _row(row_id, *, days_ago=0, **overrides):
    at = NOW - timedelta(days=days_ago)
    base = dict(
        id=row_id, severity="medium", status="open",
        alert_type="dca_level", title=f"NVDA entra en nivel {row_id} por DCA",
        company_id=7, ticker="NVDA",
        triggered_at=at, created_at=at,
    )
    base.update(overrides)
    return TriageRow(**base)


def test_estado_automatico_se_pliega_y_manda_el_mas_reciente():
    rows = triage([
        _row(1, days_ago=40, severity="high"),   # nivel alto de hace un mes
        _row(2, days_ago=10),
        _row(3, days_ago=1, severity="low"),     # estado actual: bajó
        # Otra empresa y otro tipo de estado: hechos distintos.
        _row(4, days_ago=1, company_id=8, ticker="ASTS"),
        _row(5, days_ago=1, alert_type="valuation_level",
             title="NVDA entra en nivel 2 por valoración"),
        # Sin empresa no se adivina identidad de estado.
        _row(6, days_ago=1, company_id=None, ticker=None),
        _row(7, days_ago=1, company_id=None, ticker=None),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert set(by_id) == {3, 4, 5, 6, 7}
    assert by_id[3].grouped_count == 2
    assert by_id[3].effective_severity == "low"


def test_estado_reconocido_no_resucita_copias_abiertas_viejas():
    rows = triage([
        _row(1, days_ago=5),
        _row(2, days_ago=1, status="acknowledged"),
    ], NOW)
    assert len(rows) == 1
    assert rows[0].id == 2
    assert rows[0].grouped_count == 1


def test_screener_se_pliega_por_identidad_declarada():
    rows = triage([
        _row(1, days_ago=3, alert_type="screen_new_matches", company_id=None,
             ticker=None, state_identity=("screen", 11)),
        _row(2, days_ago=1, alert_type="screen_new_matches", company_id=None,
             ticker=None, state_identity=("screen", 11)),
        _row(3, days_ago=1, alert_type="screen_new_matches", company_id=None,
             ticker=None, state_identity=("screen", 12)),
    ], NOW)
    assert {row.id for row in rows} == {2, 3}


def test_regla_del_usuario_no_se_pliega_como_estado():
    rows = triage([
        _row(1, days_ago=2, alert_type="valuation_level", user_rule=True),
        _row(2, days_ago=1, alert_type="valuation_level", user_rule=True),
    ], NOW)
    assert len(rows) == 2


def test_ruido_informativo_caducado_fuera_del_conteo_abierto():
    rows = triage([
        # Noticia vieja ya en baja por edad: caducada, fuera del abierto.
        _row(1, days_ago=45, alert_type="tracked_news", severity="critical",
             headline="NVDA anuncia un seminario para inversores",
             source_url="https://example.com/vieja"),
        # Reciente en baja: sigue contando.
        _row(2, days_ago=5, alert_type="tracked_news", severity="low",
             headline="NVDA anuncia otro seminario para inversores",
             source_url="https://example.com/nueva"),
        # Precio y tesis viejos en baja: nunca caducan solos.
        _row(3, days_ago=45, alert_type="price_below", severity="low"),
        _row(4, days_ago=45, alert_type="thesis_invalidation", severity="low"),
        # Regla del usuario vieja en baja: tampoco.
        _row(5, days_ago=45, alert_type="tracked_news", severity="low",
             user_rule=True, headline="NVDA seminario de tu regla de noticias",
             source_url="https://example.com/tuya"),
        # Reconocida vieja: vía del usuario, no caducidad automática.
        _row(6, days_ago=45, alert_type="tracked_news", severity="low",
             status="acknowledged",
             headline="NVDA seminario ya reconocido por ti",
             source_url="https://example.com/reconocida"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert by_id[1].stale_noise is True
    assert all(not by_id[i].stale_noise for i in (2, 3, 4, 5, 6))
    assert is_stale_noise(by_id[1], NOW)

    summary = backlog_summary(rows, NOW)
    # El desglose suma solo lo abierto contado; lo caducado viaja aparte
    # y sigue siendo archivable en bloque.
    assert summary["stale_facts"] == 1
    assert summary["acknowledged_facts"] == 1
    assert summary["open_facts"] == 4
    assert sum(summary["by_severity"].values()) == summary["open_facts"]
    assert summary["archive_candidates"] >= 1


def test_mismo_documento_entre_familias_es_un_solo_hecho():
    # El mismo documento SEC disparado como insider, filing, noticia e
    # invalidación de tesis sobre ese filing: un hecho por revisar, no
    # uno por productor. La copia plegada se declara en grouped_count.
    url = "https://www.sec.gov/Archives/edgar/data/123/form4.xml"
    rows = triage([
        _row(1, days_ago=1, alert_type="insider_csuite_buy", severity="high",
             headline="Directivo compra acciones de NVDA", source_url=url),
        _row(2, days_ago=1, alert_type="new_filing", severity="medium",
             headline="NVDA presenta un Form 4", source_url=url),
        _row(3, days_ago=1, alert_type="tracked_news", severity="medium",
             headline="Compra interna registrada en NVDA", source_url=url),
        _row(4, days_ago=1, alert_type="thesis_invalidation_filing",
             severity="high", headline="Filing que afecta a la tesis de NVDA",
             source_url=url),
        # Otro documento de la misma empresa: hecho distinto.
        _row(5, days_ago=1, alert_type="new_filing", severity="medium",
             headline="NVDA presenta otro documento",
             source_url="https://www.sec.gov/Archives/edgar/data/123/otro.xml"),
        # Mismo documento, otra empresa: no se pliega entre emisores.
        _row(6, days_ago=1, alert_type="insider_big_buy", severity="high",
             company_id=8, ticker="ASTS",
             headline="Directivo compra acciones de ASTS", source_url=url),
        # Precio sobre la misma URL/ficha: acción distinta, nunca se
        # pliega con el documento ni con otro cruce por compartir enlace.
        _row(7, days_ago=1, alert_type="price_below", severity="high",
             headline="NVDA cruza el nivel", source_url=url),
        _row(8, days_ago=1, alert_type="valuation_level", severity="medium",
             headline="NVDA entra en nivel de valoración", source_url=url),
    ], NOW)
    by_id = {row.id: row for row in rows}
    # Un solo representante del documento con las tres copias
    # declaradas. Insider e invalidación de tesis empatan a severidad
    # efectiva (high) y fecha, así que manda la primera copia, igual
    # que en el espejo TS (triggered-groups): el desempate por id
    # descendente de la ordenación de lista ya no elige representante.
    assert set(by_id) == {1, 5, 6, 7, 8}
    assert by_id[1].grouped_count == 3
