"""OpenFIGI is a manual enrichment source rather than an automatic horizon feed."""

from app.providers.registry import get_provider
from app.providers.wiring_registry import DEAD_CONNECTORS, KNOWN_GAPS, WIRING


def test_openfigi_manual_seed_is_partial_and_records_mapping_caps() -> None:
    provider = get_provider("openfigi")
    assert provider is not None
    for claim in ("25 peticiones/min por IP", "10 trabajos/petición", "250 peticiones/min por clave", "100 trabajos/petición"):
        assert claim in provider.quota_limit
    assert "--enrich-openfigi" in provider.cadence_ttl
    row = next(p for p in WIRING if p.key == "openfigi")
    assert row.estado == "parcial"
    assert row.flag is None
    assert [c.evidencia_simbolo for c in row.consumidores] == ["enrich_figi_openfigi"]
    assert "instrument_references" in row.almacen
    assert "solo para identificadores FIGI" in row.licencia
    assert "openfigi" not in DEAD_CONNECTORS
    assert "openfigi" in KNOWN_GAPS
