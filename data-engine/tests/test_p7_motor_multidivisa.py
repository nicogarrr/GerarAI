"""P7 fiabilidad: motor multicuenta/divisa sin exposiciones partidas.

Recorrido: lotes en varias cuentas y divisas -> pesos por ticker y
exposiciones. GBp/GBP y usd/USD son la misma exposición económica; dos
empresas que comparten ticker suman; la misma empresa en dos cuentas
cuenta una vez; sin sector/mercado/divisa es «Unknown», nunca None.
"""

from types import SimpleNamespace

from app.services.portfolio_intelligence_service import (
    PortfolioIntelligenceService,
    _weights_by_ticker,
)


def _row(company_id, ticker, currency, value, *, sector="Tech", exchange="LSE"):
    position = SimpleNamespace(id=company_id * 10, market_value_base=value, currency=currency)
    company = SimpleNamespace(
        id=company_id,
        ticker=ticker,
        exchange=exchange,
        domicile_country=None,
        sector=sector,
        factor_tags=[],
    )
    return position, company


def test_exposicion_divisa_agrupa_subunidad_y_minusculas() -> None:
    rows = [
        _row(1, "AAA", "GBp", 30.0),
        _row(2, "BBB", "GBP", 30.0),
        _row(3, "CCC", "usd", 40.0),
    ]
    exposures = PortfolioIntelligenceService._exposures(rows, 100.0)
    assert exposures["currencies"] == {"GBP": 0.6, "USD": 0.4}


def test_exposicion_sin_sector_mercado_ni_divisa_es_unknown() -> None:
    rows = [_row(1, "AAA", "", 100.0, sector=None, exchange=None)]
    exposures = PortfolioIntelligenceService._exposures(rows, 100.0)
    assert exposures["sectors"] == {"Unknown": 1.0}
    assert exposures["countries"] == {"Unknown": 1.0}
    assert exposures["currencies"] == {"Unknown": 1.0}


def test_peso_por_ticker_suma_empresas_que_comparten_simbolo() -> None:
    rows = [_row(1, "SAN", "EUR", 0.0), _row(2, "SAN", "USD", 0.0), _row(3, "IBE", "EUR", 0.0)]
    assert _weights_by_ticker(rows, {1: 0.3, 2: 0.25, 3: 0.45}) == {"SAN": 0.55, "IBE": 0.45}


def test_peso_por_ticker_no_duplica_empresa_en_varias_cuentas() -> None:
    # Dos lotes (dos cuentas) de la misma empresa: weights ya va por empresa.
    rows = [_row(1, "SAN", "EUR", 0.0), _row(1, "SAN", "EUR", 0.0)]
    assert _weights_by_ticker(rows, {1: 0.3}) == {"SAN": 0.3}
