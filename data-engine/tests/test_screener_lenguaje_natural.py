"""Screening en lenguaje natural: parseo determinista y ejecucion honesta."""
from datetime import date

from app.models import CalculatedMetric, Company, MarketPrice
from app.services.brain_screener_nl import answer_natural_screen
from app.services.brain_tool_trace import (
    build_tool_trace,
    record_tool_call,
    start_recording,
    stop_recording,
)
from app.services.screener_lenguaje_natural import (
    looks_like_screening,
    parse_natural_screen,
    run_natural_screen,
)
from tests.test_outbound_alerts import db  # noqa: F401


def test_parseo_sector_divisa_metrica_y_precio():
    screen = parse_natural_screen(
        "Busca bancos en euros con ROIC mayor del 12 % y PER menor de 15, "
        "precio menor de 20, top 5"
    )
    assert "banca" in screen.sector_terms or "bank" in screen.sector_terms
    assert screen.currency == "EUR"
    assert screen.price_max == 20
    assert screen.limit == 5
    metrics = {f.metric: f for f in screen.metric_filters}
    assert metrics["roic"].operator == ">" and metrics["roic"].value == 12
    assert metrics["roic"].percent is True
    assert metrics["pe_ratio"].operator == "<" and metrics["pe_ratio"].value == 15


def test_parseo_bolsa_y_entre_precios():
    screen = parse_natural_screen(
        "empresas tecnologicas en el NASDAQ con precio entre 50 y 300"
    )
    assert "technology" in screen.sector_terms
    assert "nasdaq" in screen.exchange_terms
    assert screen.price_min == 50 and screen.price_max == 300


def test_intencion_de_screening_no_secuestra_otras_preguntas():
    assert looks_like_screening("busca empresas de salud con margen neto mayor del 10 %")
    assert not looks_like_screening("¿como va el sector bancario?")
    assert not looks_like_screening("¿que opinas de Santander?")


def _seed(db):
    san = Company(ticker="SAN", name="Banco Santander", exchange="BME",
                  currency="EUR", sector="Financial Services",
                  industry="Banks - Diversified", company_type="bank",
                  valuation_model="dcf")
    bbva = Company(ticker="BBVA", name="Banco Bilbao", exchange="BME",
                   currency="EUR", sector="Financial Services",
                   industry="Banks - Diversified", company_type="bank",
                   valuation_model="dcf")
    db.add_all([san, bbva])
    db.commit()
    db.add_all([
        MarketPrice(company_id=san.id, date=date(2026, 12, 12), close=8.25,
                    quote_currency="EUR", source="yfinance"),
        MarketPrice(company_id=bbva.id, date=date(2026, 12, 12), close=12.0,
                    quote_currency="EUR", source="yfinance"),
        CalculatedMetric(tenant_id=1, company_id=san.id, metric="roic",
                         value=0.16, unit="decimal", period="2025",
                         fiscal_year=2025, formula="roic"),
        # BBVA sin ROIC registrado: queda fuera y se cuenta, no se inventa.
    ])
    db.commit()
    return san


def test_ejecucion_con_metrica_y_excluidas_sin_dato(db):
    _seed(db)
    screen = parse_natural_screen("bancos en euros con ROIC mayor del 12 %")
    outcome = run_natural_screen(db, screen, tenant_id=1)
    assert [r["ticker"] for r in outcome["results"]] == ["SAN"]
    assert outcome["excluded_without_metric_data"] == 1
    assert outcome["results"][0]["metrics"]["roic"]["value"] == 0.16


def test_metrica_sin_cuenta_es_error_claro(db):
    _seed(db)
    screen = parse_natural_screen("bancos con ROIC mayor del 12 %")
    try:
        run_natural_screen(db, screen, tenant_id=None)
    except ValueError as error:
        assert "solo se puede filtrar" in str(error)
    else:
        raise AssertionError("debio limitar los filtros por cuenta")


def test_cerebro_responde_screening_y_registra_traza(db):
    _seed(db)
    token = start_recording()
    response = answer_natural_screen(
        db, "Busca bancos en euros con ROIC mayor del 12 %")
    recorded = stop_recording(token)
    assert response is not None
    assert "SAN" in response.answer
    assert "Filtros entendidos" in response.answer
    assert recorded and recorded[0]["tool"] == "screener_lenguaje_natural"
    trace = build_tool_trace(response, recorded)
    assert trace[0]["tool"] == "Buscador de empresas"
    assert "1 empresas" in trace[0]["result"]


def test_traza_sin_registro_no_filtra_ruta_interna_y_oculta_secretos(db):
    token = start_recording()
    record_tool_call("consultar_tesis", {"ticker": "SAN", "api_key": "secreto"},
                     "Tesis v2")
    recorded = stop_recording(token)
    assert recorded[0]["arguments"]["api_key"] == "[oculto]"

    class FakeResponse:
        llm_trace = {"path": "company_data"}
        model = "deterministic"
        sources = [{"title": "Filing 10-K", "type": "document"}]
        context = {"ticker": "SAN"}

    trace = build_tool_trace(FakeResponse(), [])
    tools = [entry["tool"] for entry in trace]
    assert tools == ["Datos guardados", "Fuentes citadas", "Contexto de la página"]
    assert "company_data" not in str(trace)
