"""P7 fiabilidad: trazabilidad de tesis y cobertura parcial ETF/fondos.

- La misma cita oficial duplicada no degrada un dato OFICIAL a INFERIDO.
- Userinfo en la URL no disfraza un host ajeno de oficial; un puerto
  explícito en el host oficial no invalida la fuente.
- Un fondo en corto se declara en el look-through, no desaparece.
- Una composición >100 % se descarta declarando su cobertura real.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.services.portfolio_lookthrough import portfolio_lookthrough
from app.services.thesis_provenance import ORIGEN_INFERIDO, ORIGEN_OFICIAL, classify_origin

TODAY = date(2026, 12, 14)
OFFICIAL = {
    "url": "https://www.sec.gov/Archives/edgar/data/1/x/doc.htm",
    "date": "2026-08-10",
    "title": "10-Q",
    "source_type": "primary_official",
    "metric": "revenue",
    "fact_value": Decimal("1.0"),
    "unit": "USD",
    "period": "FY2025",
    "is_reported": True,
}
ITEM = {
    "key": "revenue",
    "label": "dato",
    "value": 1.0,
    "unit": "USD",
    "period": "FY2025",
    "method": "revenue reportado",
    "confidence": 0.9,
    "source_type": "driver_sourced",
}


def test_cita_oficial_duplicada_sigue_oficial() -> None:
    out = classify_origin([{**ITEM, "source_fact_ids": [1, 1]}], {1: OFFICIAL})[0]
    assert out["origen"] == ORIGEN_OFICIAL
    assert out["base_documentada"] is True
    assert len(out["fuentes"]) == 1


def test_userinfo_no_disfraza_host_ajeno() -> None:
    src = {**OFFICIAL, "url": "https://www.sec.gov@evil.example/doc.htm"}
    out = classify_origin([{**ITEM, "source_fact_ids": [1]}], {1: src})[0]
    assert out["origen"] == ORIGEN_INFERIDO


def test_puerto_explicito_en_host_oficial_vale() -> None:
    src = {**OFFICIAL, "url": "https://www.sec.gov:443/Archives/doc.htm"}
    out = classify_origin([{**ITEM, "source_fact_ids": [1]}], {1: src})[0]
    assert out["origen"] == ORIGEN_OFICIAL


def test_fondo_en_corto_se_declara_no_desaparece() -> None:
    result = portfolio_lookthrough(
        {"NVDA": 0.6, "SMH": -0.2},
        [("SMH", "NVDA", 15.0, TODAY - timedelta(days=1))],
        known_funds={"SMH"},
        today=TODAY,
    )
    assert result["status"] == "sin_datos"
    assert result["funds"] == [{
        "ticker": "SMH", "weight": -0.2, "status": "sin_datos",
        "holdings_as_of": None, "covered_pct": None,
    }]
    assert result["overlaps"] == []


def test_composicion_mayor_100_se_descarta_declarando_cobertura() -> None:
    result = portfolio_lookthrough(
        {"SMH": 0.5, "NVDA": 0.5},
        [("SMH", "NVDA", 60.2, TODAY), ("SMH", "AMD", 40.2, TODAY)],
        known_funds={"SMH"},
        today=TODAY,
    )
    assert result["status"] == "sin_datos"
    assert result["funds"][0]["covered_pct"] == 100.4
    assert result["overlaps"] == []


def test_variantes_de_caja_del_mismo_fondo_suman() -> None:
    result = portfolio_lookthrough(
        {"smh": 0.3, "SMH": 0.2, "NVDA": 0.5},
        [("SMH", "NVDA", 10.0, TODAY)],
        known_funds={"SMH"},
        today=TODAY,
    )
    assert result["funds"][0]["weight"] == 0.5
    assert result["overlaps"][0]["indirect"] == 0.05
