"""Auditoría 2026-12-15 (alertas/noticias): severidad material y dedup.

Genéricas de mercado y lifestyle con titular+URL salían «críticas» y el
mismo hecho contaba varias veces en la campana (40 -> 59). El triaje de
lectura capa lo primero a medium y pliega lo segundo en un representante:
campana y bandeja cuentan hechos, no copias.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
        _news(4, "Brookfield Corporation earnings beat, guidance raised"),
    ], NOW)
    by_id = {row.id: row.effective_severity for row in rows}
    assert by_id[1] == "medium"
    assert by_id[2] == "medium"
    assert by_id[3] == "medium"
    # Hecho material con titular y fuente verificable: crítica legítima.
    assert by_id[4] == "critical"


def test_mismo_evento_distinta_url_un_solo_hecho():
    rows = triage([
        _news(1, "Brookfield Corporation raises dividend", news_event_id=42),
        _news(2, "Brookfield Corporation raises dividend", news_event_id=42,
              source_url="https://otro.example/dividend"),
        _news(3, "BN Brookfield Corporation raises dividend",
              source_url="https://tercero.example/x"),
    ], NOW)
    # 1 y 2: mismo evento enlazado. 3: mismo titular (prefijo ticker fuera).
    # Sin evento común, 3 no se pliega con 1/2 por titular: son dos hechos
    # declarados; lo que no puede pasar es contar 1 y 2 dos veces.
    assert len(rows) == 2
    assert sum(row.grouped_count for row in rows) == 1


def test_mismo_ticker_distinta_fila_company_deduplica():
    rows = triage([
        _news(1, "Brookfield Corporation raises dividend"),
        _news(2, "Brookfield Corporation raises dividend", company_id=99,
              source_url="https://example.com/1"),
    ], NOW)
    assert len(rows) == 1
    assert rows[0].grouped_count == 1
