"""Dedup multi-clave y evidencia de fuente (frente alertas, 2026-12-15).

741 reglas / 534 abiertos: el mismo hecho ASTS llegaba en copias con
evidencias distintas (una enlazada al evento, otra sindicada solo con
titular, otra con la URL del medio) y cada una elegía una clave de
dedup distinta, así que la bandeja y la campana contaban el hecho dos
o tres veces. La identidad de noticia es multi-clave y se pliega por
cualquiera de ellas, también transitivamente.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.api.routes.alerts import _source_evidence, _triage_row
from app.services.alert_triage import TriageRow, triage

NOW = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
HEADLINE = "ASTS recorta su previsión anual de ingresos"


def _row(row_id, **overrides):
    base = dict(
        id=row_id,
        severity="high",
        status="open",
        alert_type="tracked_news",
        title=f"Noticia sobre ASTS: {HEADLINE}",
        ticker="ASTS",
        headline=HEADLINE,
        source_url=None,
        event_date=NOW - timedelta(hours=2),
        triggered_at=NOW - timedelta(hours=1),
        created_at=NOW - timedelta(hours=1),
    )
    base.update(overrides)
    return TriageRow(**base)


def test_copias_con_evidencias_distintas_son_un_solo_hecho():
    rows = [
        # Enlazada al evento, sin URL propia.
        _row(1, news_event_id=77),
        # Sindicada: solo titular-día y la URL de su medio.
        _row(2, source_url="https://medio-b.example/copia-asts"),
        # Otra regla sobre la misma URL, titular reescrito.
        _row(
            3,
            headline="AST SpaceMobile rebaja su guía anual de ingresos",
            source_url="https://medio-b.example/copia-asts?utm_source=feed",
        ),
        # Hecho distinto el mismo día: no se pliega.
        _row(
            4,
            headline="ASTS firma un contrato con un operador europeo",
            source_url="https://medio-a.example/asts-contrato",
        ),
    ]
    result = triage(rows, NOW)
    assert len(result) == 2
    grouped = [row for row in result if row.grouped_count]
    assert len(grouped) == 1
    assert grouped[0].grouped_count == 2


def test_titular_de_otro_dia_no_se_pliega_por_transitividad():
    rows = [
        _row(1, news_event_id=77),
        _row(
            2,
            event_date=NOW - timedelta(days=3),
            triggered_at=NOW - timedelta(days=3),
            created_at=NOW - timedelta(days=3),
        ),
    ]
    result = triage(rows, NOW)
    assert len(result) == 2


def test_invalidacion_de_tesis_expone_titular_y_fuente():
    alert = SimpleNamespace(
        alert_type="thesis_invalidation",
        metadata_={
            "source_headline": HEADLINE,
            "source_name": "Reuters",
            "source_url": "https://example.com/asts-guidance",
        },
    )
    headline, _public, _form = _source_evidence(
        alert, None, "https://example.com/asts-guidance")
    assert headline == HEADLINE

    company = SimpleNamespace(ticker="ASTS")
    row_alert = SimpleNamespace(
        id=9,
        severity="high",
        status="open",
        alert_type="thesis_invalidation",
        title="Revisión necesaria: cambio de tesis",
        company_id=41,
        metadata_=alert.metadata_,
        last_triggered_at=NOW - timedelta(hours=1),
        created_at=NOW - timedelta(hours=1),
        snoozed_until=None,
    )
    row = _triage_row(row_alert, company, None)
    assert row.headline == HEADLINE
    assert row.source_name == "Reuters"
    assert row.source_url == "https://example.com/asts-guidance"


def test_republisher_mention_is_not_a_new_filing():
    alert = SimpleNamespace(alert_type="news_material_update", metadata_={})
    headline = "A September 8-K gives context for the quarterly report"
    url = "https://www.fool.com/investing/article"
    event = SimpleNamespace(title=headline, url=url, metadata_={
        "source_headline": headline, "public": True, "headline_from_source": True,
    })
    assert _source_evidence(alert, event, url) == (headline, headline, None)


def test_copias_aapl_ticker_entre_parentesis_y_amp_son_un_hecho():
    # Re-test 2026-12-18: el mismo hecho llegaba duplicado con el ticker
    # entre paréntesis en un titular y la edición www…/amp en la otra
    # copia; ni el titular-día ni la URL coincidían y contaba dos veces.
    # General, sin hardcodear el ticker: vale para cualquier empresa.
    rows = [
        _row(
            1,
            ticker="AAPL",
            title="Noticia sobre AAPL: Apple recorta su previsión anual",
            headline="Apple recorta su previsión anual de ingresos",
            source_url="https://medio.example/apple-recorta",
        ),
        _row(
            2,
            ticker="AAPL",
            title="Noticia sobre AAPL: Apple (AAPL) recorta su previsión",
            headline="Apple (AAPL) recorta su previsión anual de ingresos",
            source_url="https://www.medio.example/apple-recorta/amp",
        ),
        # Hecho distinto de la misma empresa el mismo día: no se pliega.
        _row(
            3,
            ticker="AAPL",
            title="Noticia sobre AAPL: Apple firma un contrato europeo",
            headline="Apple firma un contrato con un operador europeo",
            source_url="https://medio.example/apple-contrato",
        ),
    ]
    result = triage(rows, NOW)
    assert len(result) == 2
    grouped = [row for row in result if row.grouped_count]
    assert len(grouped) == 1
    assert grouped[0].grouped_count == 1


def test_historico_sin_ventanas_compartidas_no_calcula_firmas(monkeypatch):
    from app.services import alert_triage

    def unexpected_signature(_row):
        raise AssertionError("Sin dos fechas dentro de la ventana no hay aristas posibles")

    monkeypatch.setattr(alert_triage, "_story_signature", unexpected_signature)
    rows = [
        _row(i, event_date=NOW - timedelta(days=i * 3))
        for i in range(1, 25)
    ]
    assert sorted(row.id for row in triage(rows, NOW)) == list(range(1, 25))
