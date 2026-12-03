"""Huecos de rama de los constructores de markdown de ThesisService.

Cubre los caminos que ningun test fijaba: tabla de moats, acciones de
earnings/transcripcion en error, lista de noticias por materialidad,
seccion Pendiente de fuentes y los detalles por tipo de fuente.
"""

import pytest

from app.models import Company
from app.services.thesis_service import ThesisService


def _company() -> Company:
    return Company(
        ticker="T",
        name="Test Co",
        exchange="E",
        currency="USD",
        sector="Software",
        industry="Application Software",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )


def test_moat_markdown_lists_each_moat_with_two_decimals():
    md = ThesisService()._moat_markdown(
        _company(),
        {"moat": {"note": "nota", "moats": [
            {"type": "red", "strength": 0.5, "trend": "up", "confidence": 0.75, "status": "activo"},
            {"type": "marca", "strength": 0.1, "trend": "flat", "confidence": 0.1, "status": "dudoso"},
        ]}},
    )
    assert "| red | 0.50 | up | 0.75 | activo |" in md
    assert "marca" in md


def test_earnings_markdown_ok_with_time_and_eps_and_transcript_ok():
    md = ThesisService()._earnings_markdown({
        "earnings": {"status": "ok", "next_date": "2026-07-01", "time": "after_market", "eps_forecast": 1.25},
        "transcript": {"status": "ok", "title": "Call 1T26", "period": "1T26"},
    })
    assert "Próximos resultados (estimado): 2026-07-01" in md
    assert "EPS estimado 1.25" in md
    assert "Última transcripción: Call 1T26 (1T26)." in md


def test_earnings_markdown_error_shows_detail_and_action():
    md = ThesisService()._earnings_markdown({
        "earnings": {"status": "error", "detail": "sin fecha de resultados", "action": "Configura Finnhub"},
        "transcript": {"status": "error", "detail": "pendiente transcripción.", "action": "Sube la transcripción"},
    })
    assert "Próximos resultados: pendiente (sin fecha de resultados)." in md
    assert "Acción: Configura Finnhub" in md
    assert "Transcripción: pendiente transcripción." in md
    assert "Acción: Sube la transcripción" in md


def test_news_markdown_lists_material_items():
    md = ThesisService()._news_markdown({
        "news": {"items": [
            {"date": "2026-06-01", "source": "SEC", "title": "8-K presentado", "materiality": 7},
        ]},
    })
    assert "- 2026-06-01 [SEC] 8-K presentado (materialidad 7)" in md


def test_news_markdown_without_items_is_honest_and_adds_action():
    md = ThesisService()._news_markdown({"news": {"detail": "sin noticias ingeridas", "action": "Revisa el ingest"}})
    assert "pendiente (sin noticias ingeridas). Acción: Revisa el ingest" in md
    md = ThesisService()._news_markdown({"news": {}})
    assert "pendiente (sin noticias ingeridas)." in md


def test_sources_markdown_separates_conseguido_and_pendiente_with_action():
    md = ThesisService()._sources_markdown({
        "earnings": {"status": "ok", "next_date": "2026-07-01"},
        "fundamentals": {"status": "error", "detail": "caído", "action": "Reintentar"},
    })
    assert "Conseguido:" in md and "Pendiente:" in md
    assert "- Fundamentales: pendiente (caído) | Acción: Reintentar" in md
    assert "- Fecha de resultados: conseguido (próximos 2026-07-01)" in md


def test_source_ok_detail_market_lists_price_cap_and_name():
    detail = ThesisService()._source_ok_detail(
        "market", {"source": "yahoo", "price": 10.5, "market_cap": 2_500_000_000, "name": "Acme"}
    )
    assert "precio 10.5" in detail
    assert "capitalización 2500000000" in detail
    assert "nombre 'Acme'" in detail


def test_source_ok_detail_fundamentals_variants():
    svc = ThesisService()
    with_date = svc._source_ok_detail(
        "fundamentals", {"source": "seed", "detail": "12 hechos", "last_refreshed_at": "2026-06-01"}
    )
    assert with_date == "seed: 12 hechos Fecha: 2026-06-01."
    unchanged = svc._source_ok_detail(
        "fundamentals", {"source": "seed", "facts_imported": 0, "already_present": 5, "metrics": ["rev"]}
    )
    assert unchanged == "seed: 5 hechos ya importados, sin novedades. Métricas cubiertas: rev"
    mixed = svc._source_ok_detail(
        "fundamentals", {"source": "seed", "facts_imported": 3, "already_present": 2}
    )
    assert mixed == "seed, 3 hechos importados (2 ya presentes)"


def test_source_ok_detail_remaining_source_kinds():
    svc = ThesisService()
    assert svc._source_ok_detail(
        "filings", {"source": "SEC", "items": [{"form": "10-Q", "filing_date": "2026-05-01"}]}
    ) == "SEC: 10-Q 2026-05-01"
    assert svc._source_ok_detail("news", {"items": [{}, {}]}) == "2 eventos materiales"
    assert svc._source_ok_detail("earnings", {"next_date": "2026-07-01"}) == "próximos 2026-07-01"
    assert svc._source_ok_detail("transcript", {"title": "Call", "period": "1T26"}) == "Call (1T26)"
    assert svc._source_ok_detail(
        "ir", {"source": "web", "items": [{"title": "A"}, {"title": "B"}]}
    ) == "web: 2 comunicados (A; B)"
    assert svc._source_ok_detail("external_theses", {"items": [{}]}) == "1 tesis pegadas"
    insider = svc._source_ok_detail(
        "insider",
        {"source": "SEC", "buys": {"trades": 2}, "sells": {"trades": 1}, "window_days": 90, "reading": "compras netas"},
    )
    assert insider == "SEC: 2 compras y 1 ventas en 90 días. compras netas"
    holders = svc._source_ok_detail(
        "holders", {"source": "SEC", "holders_count": 3, "managers_with_data": 10, "report_date": "2026-03-31"}
    )
    assert holders == "SEC: 3 de 10 gestores revisados lo declaran (periodo 2026-03-31)"
    assert svc._source_ok_detail("desconocida", {"source": "x"}) == "x"


def test_sources_markdown_without_pending_has_no_pendiente_section():
    all_ok = {
        "fundamentals": {"status": "ok", "facts_imported": 1, "source": "seed"},
        "market": {"status": "ok", "source": "yahoo"},
        "filings": {"status": "ok", "source": "SEC", "items": []},
        "news": {"status": "ok", "items": []},
        "earnings": {"status": "ok", "next_date": "2026-07-01"},
        "transcript": {"status": "ok", "title": "Call", "period": "1T26"},
        "ir": {"status": "ok", "source": "web", "items": []},
        "external_theses": {"status": "ok", "items": []},
        "insider": {"status": "ok", "source": "SEC", "buys": {}, "sells": {}, "window_days": 90, "reading": "-"},
        "holders": {"status": "ok", "source": "SEC"},
    }
    md = ThesisService()._sources_markdown(all_ok)
    assert "Pendiente:" not in md
    assert "Conseguido:" in md


def test_source_ok_detail_market_with_partial_data():
    svc = ThesisService()
    assert svc._source_ok_detail("market", {"source": "yahoo", "name": "Acme"}) == "yahoo: nombre 'Acme'"
    assert svc._source_ok_detail("market", {"source": "yahoo"}) == "yahoo"


def test_moat_markdown_missing_or_none_scores_are_nd_never_zero():
    # Regla «ausente = N/D, nunca 0»: antes un None rompia con TypeError y
    # una clave ausente se pintaba como 0.00, un dato inventado.
    md = ThesisService()._moat_markdown(
        _company(),
        {"moat": {"moats": [
            {"type": "red", "strength": None, "trend": "up", "confidence": 0.75, "status": "activo"},
            {"type": "marca", "trend": "flat", "status": "dudoso"},
            {"type": "escala", "strength": 0, "trend": "flat", "confidence": 0, "status": "activo"},
        ]}},
    )
    assert "| red | N/D | up | 0.75 | activo |" in md
    assert "| marca | N/D | flat | N/D | dudoso |" in md
    # Un 0 explicito es un dato real y se muestra.
    assert "| escala | 0.00 | flat | 0.00 | activo |" in md


def test_earnings_markdown_ok_without_time_or_eps_forecast():
    md = ThesisService()._earnings_markdown({
        "earnings": {"status": "ok", "next_date": "2026-07-01"},
        "transcript": {"status": "error", "detail": "pendiente"},
    })
    assert "Próximos resultados (estimado): 2026-07-01." in md
    assert "EPS" not in md


def test_valuation_markdown_partial_declares_assumptions_not_reported_data():
    valuation = {
        "status": "partial",
        "current_price": 10.0,
        "bear_value": 8.0,
        "base_value": 12.0,
        "bull_value": 15.0,
        "expected_value": 12.5,
        "margin_of_safety": 0.2,
        "missing_inputs": ["shares_outstanding"],
        "trace": {
            "engine": "dcf",
            "valuation_basis": "indicative_assumptions",
            "assumed": {
                "fcf_margin_base": 0.1,
                "fcf_margin_band": [0.05, 0.15],
                "revenue_floor_used": True,
                "revenue_growth": 0.03,
                "wacc": 0.09,
                "terminal_growth": 0.02,
            },
        },
    }
    md = ThesisService()._valuation_markdown(valuation)
    assert md.startswith("**RANGO INDICATIVO PARCIAL — no es un valor justo final**")
    assert "margen FCF base 10 % (banda 5 % / 15 %)" in md
    assert "suelo de ingresos de 1 $ (sin ingresos coherentes)" in md
    assert "WACC 9 %" in md
    assert "Supuestos del motor de valoración (NO son datos reportados)" in md
    assert "Aún falta antes de publicar:" in md


def test_valuation_markdown_partial_without_assumptions_is_nd_and_honest():
    valuation = {
        "status": "partial",
        "trace": {
            "engine": "dcf",
            "notice": "INDICATIVE RANGE assumed fcf margin",
        },
    }
    md = ThesisService()._valuation_markdown(valuation)
    # OJO: _pct_es(None) pinta "None" hoy; no se fija ese copy aqui porque
    # contradice la regla «ausente = N/D» y va reportado como bug aparte.
    assert "(banda N/D)" in md
    assert "N/D significa que este motor no los pudo fijar" in md
    assert "suelo de ingresos" not in md
    assert "- este motor no lista inputs faltantes" in md
    # El aviso del motor se traduce: nunca texto en inglés crudo en el memo.
    assert "RANGO INDICATIVO: usa un margen FCF supuesto" in md
    assert "INDICATIVE RANGE assumed" not in md


@pytest.mark.parametrize(
    ("confirmed", "expected"),
    [
        (True, "Próximos resultados: 2026-07-01."),
        (False, "Próximos resultados (estimado): 2026-07-01."),
        (None, "Próximos resultados (estimado): 2026-07-01."),
    ],
)
def test_earnings_markdown_is_firm_only_when_confirmed(confirmed, expected):
    earnings = {"status": "ok", "next_date": "2026-07-01"}
    if confirmed is not None:
        earnings["confirmed"] = confirmed
    md = ThesisService()._earnings_markdown({"earnings": earnings, "transcript": {"status": "error"}})
    assert expected in md
    if confirmed is True:
        assert "(estimado): 2026-07-01" not in md


def test_earnings_markdown_pending_branch_is_unchanged():
    md = ThesisService()._earnings_markdown({"earnings": {"status": "pending", "detail": "x"}})
    assert "Próximos resultados: pendiente (x)." in md
