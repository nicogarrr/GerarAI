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
        _news(4, "Brookfield Corporation guidance cut, earnings miss",
              impact_direction="negative"),
    ], NOW)
    by_id = {row.id: row.effective_severity for row in rows}
    assert by_id[1] == "medium"
    assert by_id[2] == "medium"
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
