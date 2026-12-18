"""Ruido editorial heredado fuera del conteo abierto y pliegue por artículo.

Re-test 2026-12-18 (2.211 abiertas, 74 crítica/alta): tras el contador
canónico (#10452) y la severidad significativa (#10453), el total abierto
seguía incluyendo opinión/listas/genéricas/promocionales recientes —una
copia por empresa mencionada en la lista— aunque el productor actual ya
no crea esos avisos. En lectura salen del conteo desde ya (visibles en
el historial) y el mismo artículo de opinión/lista se pliega entre
empresas. Rumor, regla del usuario, filing e invalidación de tesis no
entran en esta vía, y un hecho adverso real sigue contando.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_triage import TriageRow, triage

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def _row(row_id, *, ticker="ASTS", headline=None, days_ago=0, **overrides):
    at = NOW - timedelta(days=days_ago)
    base = dict(
        id=row_id, severity="critical", status="open",
        alert_type="tracked_news", title=f"Noticia sobre {ticker}: {headline}",
        ticker=ticker, headline=headline,
        source_url=f"https://example.com/articulo-{row_id}",
        source_name="Example", event_date=at, triggered_at=at, created_at=at,
    )
    base.update(overrides)
    return TriageRow(**base)


def test_lista_misma_copia_por_empresa_se_pliega_y_no_cuenta_abierta():
    headline = "7 stocks to buy before the end of the year"
    url = "https://example.com/7-stocks-to-buy"
    rows = triage([
        _row(1, ticker="ASTS", headline=headline, source_url=url),
        _row(2, ticker="NVDA", headline=headline, source_url=url),
        _row(3, ticker="SAN.MC", headline=headline, source_url=url),
        _row(4, ticker="BRK.B", headline=headline, source_url=url),
    ], NOW)
    assert len(rows) == 1
    assert rows[0].grouped_count == 3
    assert rows[0].effective_severity == "low"
    assert rows[0].stale_noise is True


def test_opinion_reciente_fuera_del_conteo_sin_esperar_30_dias():
    rows = triage([
        _row(1, ticker="NVDA",
             headline="Opinion: Nvidia is still overvalued after the rally"),
        _row(2, ticker="SAN.MC",
             headline="¿Es momento de comprar Santander tras la caída?"),
    ], NOW)
    assert [row.stale_noise for row in rows] == [True, True]
    assert all(row.effective_severity == "low" for row in rows)


def test_generica_y_promocional_recientes_fuera_del_conteo():
    rows = triage([
        _row(1, ticker="ASTS", severity="high",
             headline="Stock market today: Dow rises as investors wait"),
        _row(2, ticker="NVDA", severity="high", promotional=True,
             headline="This secret stock could make you rich overnight"),
    ], NOW)
    assert [row.stale_noise for row in rows] == [True, True]
    assert all(row.effective_severity == "medium" for row in rows)


def test_hecho_adverso_y_rumor_siguen_contando():
    rows = triage([
        _row(1, ticker="ASTS", impact_direction="negative",
             headline="AST SpaceMobile cuts guidance and delays satellite launch"),
        _row(2, ticker="NVDA", severity="high",
             headline="Nvidia reportedly weighs a new chip partnership"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert by_id[1].stale_noise is False
    assert by_id[1].effective_severity == "critical"
    # El rumor se lee hoy (alta como mucho): no es ruido editorial cerrado.
    assert by_id[2].stale_noise is False
    assert by_id[2].effective_severity == "high"


def test_regla_usuario_filing_e_invalidacion_no_salen_del_conteo():
    headline = "5 reasons to buy this stock right now"
    rows = triage([
        _row(1, ticker="ASTS", headline=headline, user_rule=True),
        _row(2, ticker="NVDA", headline=headline, event_form="8-K"),
        _row(3, ticker="SAN.MC", headline=headline,
             alert_type="thesis_invalidation"),
    ], NOW)
    assert len(rows) == 3
    assert all(row.stale_noise is False for row in rows)


def test_ruido_no_expulsa_hecho_fresco_de_su_severidad():
    rows = triage([
        _row(1, ticker="ASTS", severity="medium",
             headline="Opinion: AST SpaceMobile looks overvalued here"),
        _row(2, ticker="NVDA", severity="medium", days_ago=2,
             headline="Nvidia signs a supply contract with a cloud provider"),
    ], NOW)
    # El hecho fresco ordena antes que el ruido aunque este sea más reciente.
    assert [row.id for row in rows] == [2, 1]
