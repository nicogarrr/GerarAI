"""ETF al bloque IIC art. 75.3.j (2227/2229/2235/2236), Renta 2025.

Fuente: ayuda AEAT 7.6.6.2 (apartado F2) y Orden HAC/277/2026; el bloque
propio de ETF/fondos cotizados es nuevo en la Renta 2025.
"""

from app.services.tax_advisor_export import build_advisor_csv
from app.services.tax_irpf_filing import build_casillas


def _bucket(ticker, kind, proceeds, cost):
    return {
        "ticker": ticker,
        "asset_kind": kind,
        "sales": [{
            "date": "2025-06-15",
            "proceeds_base": proceeds,
            "cost_base": cost,
            "gain_base": proceeds - cost,
            "over_sell": False,
        }],
    }


def test_etf_no_entra_en_acciones_negociadas():
    casillas = build_casillas([], [
        _bucket("AAPL", "accion", 1000.0, 800.0),
        _bucket("VWCE", "etf", 500.0, 600.0),
    ], 2025)
    acciones = casillas["acciones_negociadas"]
    etf = casillas["etf_iic_75_3_j"]
    assert acciones["0328_transmision_global"] == 1000.0
    assert acciones["0339_suma_ganancias"] == 200.0
    assert etf["2227_transmision_global"] == 500.0
    assert etf["2229_adquisicion_global"] == 600.0
    assert etf["2235_suma_ganancias"] == 0.0
    assert etf["2236_suma_perdidas"] == 100.0
    assert casillas["kind_unknown_tickers"] == []


def test_sin_identificacion_no_se_adivina_y_se_avisa():
    casillas = build_casillas([], [_bucket("XYZ", "desconocido", 10.0, 4.0)], 2025)
    assert casillas["acciones_negociadas"]["0328_transmision_global"] == 10.0
    assert casillas["etf_iic_75_3_j"]["rows"] == []
    assert casillas["kind_unknown_tickers"] == ["XYZ"]


def test_csv_pack_incluye_etf_aviso_y_fuentes_aeat():
    report = {
        "summary": {},
        "filing": {
            "available": True,
            "casillas": build_casillas([], [
                _bucket("VWCE", "etf", 500.0, 600.0),
                _bucket("XYZ", "desconocido", 10.0, 4.0),
            ], 2025),
        },
        "realized": [],
        "dividends": [],
    }
    csv_text = build_advisor_csv(report, None, 2025)
    assert "2227_etf_transmision_global;500.0" in csv_text
    assert "2236_etf_suma_perdidas;100.0" in csv_text
    assert "tipo_valor_sin_identificar" in csv_text
    assert "FUENTES_AEAT;manual_practico_renta_2025;https://sede.agenciatributaria.gob.es/" in csv_text
