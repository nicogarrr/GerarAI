"""Auditoría 2026-12-15 (alertas/noticias): severidad material y dedup.

Genéricas de mercado y lifestyle con titular+URL salían «críticas» y el
mismo hecho contaba varias veces en la campana (40 -> 59). El triaje de
lectura capa lo primero a medium y pliega lo segundo en un representante:
campana y bandeja cuentan hechos, no copias.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from app.services import alert_triage
from app.services.alert_triage import TriageRow, triage

NOW = datetime(2026, 12, 15, 1, 0, tzinfo=UTC)


def _news(row_id: int, headline: str, **kw) -> TriageRow:
    base = dict(
        id=row_id, severity="critical", status="open",
        alert_type="tracked_news", title=f"Noticia sobre BN: {headline}",
        company_id=7, ticker="BN", headline=headline,
        source_url=f"https://example.com/{row_id}",
        event_date=NOW - timedelta(hours=2),
        triggered_at=NOW - timedelta(hours=1),
        created_at=NOW - timedelta(hours=1),
    )
    base.update(kw)
    return TriageRow(**base)


def test_generica_y_lifestyle_nunca_criticas_ni_altas():
    rows = triage([
        _news(1, "Stock market today: Dow closes higher"),
        _news(2, "Stocks to watch this week", severity="high"),
        _news(3, "Parenting coach shares career tips"),
        _news(4, "Brookfield Corporation guidance cut, earnings miss",
              impact_direction="negative"),
    ], NOW)
    by_id = {row.id: row.effective_severity for row in rows}
    assert by_id[1] == "medium"
    assert by_id[2] == "low"  # lista («stocks to watch»): género lista, baja
    assert by_id[3] == "medium"
    # Hecho adverso material con titular y fuente: crítica legítima.
    assert by_id[4] == "critical"


def test_mismo_evento_distinta_url_un_solo_hecho():
    rows = triage([
        _news(1, "Brookfield Corporation raises dividend", news_event_id=42),
        _news(2, "Brookfield Corporation raises dividend", news_event_id=42,
              source_url="https://otro.example/dividend"),
        _news(3, "BN Brookfield Corporation raises dividend",
              source_url="https://tercero.example/x"),
    ], NOW)
    # 1 y 2: mismo evento enlazado. 3: mismo titular el mismo día
    # (prefijo ticker fuera) por otro medio: es la misma historia
    # sindicada y se agrupa en el mismo representante (duplicado BN
    # sin agrupar, auditoría 2026-12-15), no un segundo hecho.
    assert len(rows) == 1
    assert rows[0].grouped_count == 2


def test_mismo_ticker_distinta_fila_company_deduplica():
    rows = triage([
        _news(1, "Brookfield Corporation raises dividend"),
        _news(2, "Brookfield Corporation raises dividend", company_id=99,
              source_url="https://example.com/1"),
    ], NOW)
    assert len(rows) == 1
    assert rows[0].grouped_count == 1


def test_direccion_manda_sobre_materialidad():
    """Crítica = riesgo adverso de hoy, no «noticia importante»."""
    rows = triage([
        # Desestimación favorable (caso UNH): cierra el riesgo -> media,
        # aunque la dirección declarada viniera mal como negativa.
        _news(1, "Judge dismisses shareholder lawsuit against UnitedHealth",
              ticker="UNH", impact_direction="negative"),
        _news(2, "UnitedHealth desestima la demanda de los accionistas",
              ticker="UNH", impact_direction="positive"),
        # Positiva material: se lee (alta), no alarma (nunca crítica).
        _news(3, "Brookfield Corporation earnings beat, guidance raised",
              ticker="BN", impact_direction="positive"),
        _news(4, "Brookfield Corporation presenta su plan anual",
              ticker="BAM", impact_direction="neutral"),
        _news(5, "Brookfield Corporation resultados mixtos del trimestre",
              ticker="BIP", impact_direction="mixed"),
        # Adversa material con titular y fuente: crítica legítima.
        _news(6, "Brookfield Corporation guidance cut, earnings miss",
              ticker="BEP", impact_direction="negative"),
        # Tipo positivo explícito sin dirección declarada: alta como mucho.
        _news(7, "Brookfield Corporation raises dividend", ticker="BEPC",
              alert_type="news_material_positive"),
    ], NOW)
    by_id = {row.id: row.effective_severity for row in rows}
    assert by_id[1] == "medium"
    assert by_id[2] == "medium"
    assert by_id[3] == "high"
    assert by_id[4] == "medium"
    assert by_id[5] == "high"
    assert by_id[6] == "critical"
    assert by_id[7] == "high"


def test_historia_reescrita_una_pieza_impacto_mixto_no_critica():
    """La misma historia que Noticias agrupa en una fila «3 fuentes»
    llegaba a Alertas como tres tarjetas con severidad e impacto
    contradictorios (crítica negativa, alta positiva, media neutra):
    cada copia traía URL y titular reescrito propios y la identidad
    exacta no las encontraba."""
    rows = triage([
        _news(1, "AST SpaceMobile and AT&T expand FirstNet satellite "
                 "coverage for first responders",
              ticker="ASTS", severity="critical",
              impact_direction="negative"),
        _news(2, "AT&T and AST SpaceMobile bring FirstNet satellite "
                 "coverage to responders",
              ticker="ASTS", severity="high",
              impact_direction="positive",
              source_url="https://otro.example/firstnet"),
        _news(3, "FirstNet first responders gain AST SpaceMobile "
                 "satellite coverage through AT&T",
              ticker="ASTS", severity="medium",
              impact_direction="neutral",
              source_url="https://tercero.example/firstnet"),
        # Hecho distinto de la misma empresa el mismo día: no se pliega
        # por compartir nombre y tema con la historia agrupada.
        _news(4, "AST SpaceMobile launches BlueBird satellite from "
                 "Cape Canaveral spaceport",
              ticker="ASTS", severity="high",
              impact_direction="positive",
              source_url="https://cuarto.example/bluebird"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert set(by_id) == {1, 4}
    # Una pieza con las copias declaradas; impacto de la historia
    # (mixto, como en Noticias) y nunca crítica por una sola copia.
    assert by_id[1].grouped_count == 2
    assert by_id[1].impact_direction == "mixed"
    assert by_id[1].effective_severity == "high"


def test_reescritura_no_pliega_cifras_distintas_ni_opinion_tine():
    rows = triage([
        # Precio objetivo 110 frente a 95: hechos distintos aunque la
        # plantilla del titular sea la misma.
        _news(1, "BofA raises ASTS price target to 110 on satellite outlook",
              ticker="ASTS", severity="high",
              impact_direction="positive"),
        _news(2, "Goldman cuts ASTS price target to 95 on satellite outlook",
              ticker="ASTS", severity="critical",
              impact_direction="negative",
              source_url="https://otro.example/pt95"),
        # La opinión republicada de la misma historia se pliega tras el
        # hecho y no tiñe su impacto ni lo convierte en mixto.
        _news(3, "AST SpaceMobile and AT&T expand FirstNet satellite "
                 "coverage for first responders",
              ticker="ASTS", severity="critical",
              impact_direction="negative",
              source_url="https://tercero.example/hecho"),
        _news(4, "The bull case for AST SpaceMobile FirstNet satellite "
                 "coverage responders",
              ticker="ASTS", severity="critical",
              impact_direction="positive",
              source_url="https://cuarto.example/opinion"),
    ], NOW)
    by_id = {row.id: row for row in rows}
    assert {1, 2} <= set(by_id)
    assert by_id[3].grouped_count == 1
    assert by_id[3].impact_direction == "negative"
    assert by_id[3].effective_severity == "high"  # sin vocabulario material/adverso en el titular, no crítica


def test_historial_descarta_comparaciones_fuera_de_la_ventana(monkeypatch):
    calls = 0
    compare = alert_triage._same_story_rewrite

    def counted(*args):
        nonlocal calls
        calls += 1
        return compare(*args)

    monkeypatch.setattr(alert_triage, "_same_story_rewrite", counted)
    headline = "Brookfield satellite infrastructure coverage responders"
    rows = [
        _news(i, headline, event_date=NOW - timedelta(days=5 * i))
        for i in range(1, 81)
    ]
    rows += [
        _news(81, headline, event_date=NOW),
        _news(
            82, "Satellite infrastructure coverage responders Brookfield",
            event_date=None,
            triggered_at=(NOW - timedelta(hours=48)).astimezone(timezone(timedelta(hours=5))),
        ),
        _news(
            83, "Infrastructure satellite coverage Brookfield responders",
            event_date=None, triggered_at=None, created_at=None,
        ),
    ]

    result = triage(rows, NOW)

    assert len(result) == 82
    grouped = [(row.id, row.grouped_count) for row in result if row.grouped_count]
    assert grouped == [(81, 1)]
    assert {row.id for row in result} == set(range(1, 84)) - {82}
    assert calls == 1


def test_historial_denso_reutiliza_rasgos_sin_mezclar_cifras(monkeypatch):
    preparations = []
    comparisons = 0
    prepare = alert_triage._story_match
    compare = alert_triage._same_story_rewrite

    def counted_prepare(row, signature):
        preparations.append(row.id)
        return prepare(row, signature)

    def counted_compare(*args):
        nonlocal comparisons
        comparisons += 1
        return compare(*args)

    monkeypatch.setattr(alert_triage, "_story_match", counted_prepare)
    monkeypatch.setattr(alert_triage, "_same_story_rewrite", counted_compare)
    rows = [
        _news(i, f"Brookfield launches satellite infrastructure project tranche {i}")
        for i in range(1, 49)
    ]
    rows.append(
        _news(49, "Satellite infrastructure project tranche 1 launches Brookfield")
    )

    result = triage(rows, NOW)

    assert [(row.id, row.grouped_count) for row in result if row.grouped_count] == [(1, 1)]
    assert {row.id for row in result} == set(range(1, 49))
    assert comparisons > 500  # titulares cercanos, hechos con cifras distintas
    assert sorted(preparations) == list(range(1, 50))


def test_historial_cubo_saturado_cuenta_filas_sin_fecha():
    headlines = [
        "Brookfield satellite infrastructure coverage responders",
        "Satellite infrastructure coverage responders Brookfield",
    ]

    def rows(undated: int):
        return [
            _news(1, headlines[0]),
            _news(2, headlines[1]),
            *(
                _news(i, headlines[0], event_date=None, triggered_at=None, created_at=None)
                for i in range(3, 3 + undated)
            ),
        ]

    allowed = triage(rows(198), NOW)
    saturated = triage(rows(199), NOW)
    assert len(allowed) == 199
    assert len(saturated) == 201
    assert sum(row.grouped_count for row in allowed) == 1
    assert not any(row.grouped_count for row in saturated)


def test_historial_conectividad_transitiva_en_ventanas_solapadas():
    rows = [
        _news(1, "Brookfield satellite infrastructure coverage responders", event_date=NOW),
        _news(2, "Satellite infrastructure coverage responders Brookfield", event_date=NOW - timedelta(days=2)),
        _news(3, "Infrastructure satellite coverage Brookfield responders", event_date=NOW - timedelta(days=4)),
    ]
    first = triage(rows, NOW)
    second = triage(list(reversed(rows)), NOW)
    assert [(row.id, row.grouped_count) for row in first] == [(1, 2)]
    assert [(row.id, row.grouped_count) for row in second] == [(1, 2)]


def test_historial_frontera_exclusiva_y_desempate_con_fecha_identica():
    rows = [
        _news(2, "Satellite infrastructure coverage responders Brookfield", event_date=NOW),
        _news(1, "Brookfield satellite infrastructure coverage responders", event_date=NOW),
        _news(
            3,
            "Infrastructure satellite coverage Brookfield responders",
            event_date=NOW - timedelta(days=2, microseconds=1),
        ),
    ]
    result = triage(rows, NOW)
    assert [(row.id, row.grouped_count) for row in result if row.grouped_count] == [(1, 1)]
    assert {row.id for row in result} == {1, 3}
