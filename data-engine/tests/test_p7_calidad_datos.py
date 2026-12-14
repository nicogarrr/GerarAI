"""P7 fiabilidad: la calidad de datos nunca declara un falso OK.

Media cero con valores opuestos, NaN de un proveedor, drill de
restauración fechado en el futuro y éxito de ingesta futuro salían
«agree»/«ok». Un dato corrupto se declara, no se aprueba.
"""

from datetime import UTC, datetime, timedelta

from app.services.data_quality_registry import (
    ingestion_supervision,
    provider_discrepancies,
    restore_drill_status,
)

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def _obs(provider: str, value) -> dict:
    return {"provider": provider, "metric": "eps", "period": "2025", "unit": "EUR", "value": value}


def test_media_cero_con_valores_opuestos_es_discrepancia() -> None:
    rows = provider_discrepancies([_obs("a", -100), _obs("b", 100)])
    assert rows[0]["status"] == "discrepancy"
    assert rows[0]["spread_pct"] is None


def test_nan_de_un_proveedor_no_es_acuerdo() -> None:
    rows = provider_discrepancies([_obs("a", float("nan")), _obs("b", 100), _obs("c", 100)])
    assert rows[0]["status"] == "discrepancy"
    assert rows[0]["invalid_values"] == 1
    assert rows[0]["values"] == [100.0, 100.0]


def test_valores_iguales_en_cero_si_acuerdan() -> None:
    rows = provider_discrepancies([_obs("a", 0), _obs("b", 0)])
    assert rows[0]["status"] == "agree"
    assert rows[0]["spread_pct"] == 0.0


def test_drill_futuro_no_es_ok() -> None:
    result = restore_drill_status(
        [{"pillar": "db", "last_verified_restore": (NOW + timedelta(days=30)).isoformat()}],
        now=NOW,
    )
    assert result["pillars"][0]["status"] == "unknown"
    assert result["pillars"][0]["due_at"] is None
    assert result["summary"] == {"unknown": 1}


def test_exito_de_ingesta_futuro_no_es_ok() -> None:
    result = ingestion_supervision(
        [{
            "source": "precios",
            "last_attempt": (NOW + timedelta(hours=1)).isoformat(),
            "last_success": (NOW + timedelta(hours=1)).isoformat(),
            "errors": 0,
        }],
        now=NOW,
    )
    assert result["ingestions"][0]["status"] == "degraded"
