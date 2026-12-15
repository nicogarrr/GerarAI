"""Hecho rutinario != crítica/alta; dedup SAN/SAN.MC (auditoría 2026-12-15).

70 crítica/alta con seminarios antifraude, nombramientos y lanzamientos
pintados como «crítica»: la materialidad del productor heredaba la
gravedad de la palabra («fraude») y la proyección solo degradaba la
genérica de mercado/lifestyle. Lógica pura, sin BD.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_triage import TriageRow, triage

NOW = datetime(2026, 12, 15, 12, 30, tzinfo=UTC)


def _row(id_, headline, **over):
    base = dict(
        id=id_, severity="critical", status="open", alert_type="tracked_news",
        title=f"Noticia sobre SAN: {headline}", company_id=1, ticker="SAN",
        headline=headline, source_url=f"https://example.com/n{id_}",
        triggered_at=NOW - timedelta(hours=2), created_at=NOW - timedelta(hours=2),
    )
    base.update(over)
    return TriageRow(**base)


def test_rutinario_no_es_critica_ni_alta():
    headlines = [
        "Banco Santander organiza un seminario antifraude para clientes",
        "Santander hosts an anti-fraud awareness webinar this week",
        "Santander anuncia el nombramiento de una nueva directora de riesgos",
        "Santander appoints a new head of retail banking in Spain",
        "Santander lanza una nueva tarjeta para jóvenes en España",
        "Santander launches a new app for small business customers",
    ]
    rows = triage([_row(i, h, company_id=i, ticker=f"T{i}")
                   for i, h in enumerate(headlines, 1)], NOW)
    assert [r.effective_severity for r in rows] == ["medium"] * len(headlines)


def test_hecho_grave_en_el_mismo_titular_si_encabeza():
    headlines = [
        "Santander nombra consejero delegado tras la dimisión del anterior",
        "Santander retrasa el lanzamiento y retira el producto del mercado",
        "Santander, investigada por fraude en la venta de productos",
    ]
    rows = triage([_row(i, h, company_id=i, ticker=f"T{i}")
                   for i, h in enumerate(headlines, 1)], NOW)
    assert [r.effective_severity for r in rows] == ["critical"] * len(headlines)


def test_dedup_misma_empresa_con_y_sin_sufijo_de_bolsa():
    headline = "Santander recorta su previsión anual de ingresos"
    rows = triage([
        _row(1, headline, ticker="SAN"),
        _row(2, headline, ticker="SAN.MC", company_id=2,
             source_url="https://otro.example/copia"),
        # Otra empresa con el mismo titular no se pliega.
        _row(3, headline, ticker="BBVA", company_id=3,
             source_url="https://otro.example/bbva"),
    ], NOW)
    assert len(rows) == 2
    assert sum(r.grouped_count for r in rows) == 1


def test_badge_cuenta_solo_lo_accionable_tras_el_triaje():
    rows = triage([
        _row(1, "Santander organiza un seminario antifraude para clientes"),
        _row(2, "Santander recorta su previsión anual de ingresos",
             company_id=2, ticker="BBVA"),
    ], NOW)
    actionable = [r for r in rows if r.effective_severity in ("critical", "high")]
    assert [r.id for r in actionable] == [2]


def test_positivo_nunca_critica_en_ninguna_familia():
    # General, varias empresas y tipos: la dirección positiva capa a
    # «high» también fuera de la familia noticia (filing, tesis, earnings),
    # donde antes heredaba «crítica» de la materialidad.
    cases = [
        ("new_filing", "NVDA", "Nvidia presenta resultados récord del trimestre"),
        ("thesis_watch", "BBVA", "BBVA eleva su previsión de beneficio anual"),
        ("earnings_release", "ITX", "Inditex supera las previsiones de ventas"),
        ("tracked_news", "SAN", "Santander anuncia una recompra de acciones"),
    ]
    rows = triage([
        _row(i, h, company_id=i, ticker=ticker, alert_type=kind,
             impact_direction="positive")
        for i, (kind, ticker, h) in enumerate(cases, 1)
    ], NOW)
    assert [r.effective_severity for r in rows] == ["high"] * len(cases)


def test_adverso_sigue_critica_y_precio_conserva_su_regla():
    rows = triage([
        _row(1, "Nvidia recorta su previsión por restricciones de exportación",
             ticker="NVDA", alert_type="new_filing", impact_direction="negative"),
        _row(2, "Precio por encima del nivel fijado por el usuario",
             company_id=2, ticker="BBVA", alert_type="price_above",
             impact_direction="positive", user_rule=True),
    ], NOW)
    assert [r.effective_severity for r in rows] == ["critical", "critical"]
