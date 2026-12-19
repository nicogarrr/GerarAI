"""Inventario de proveedores + degradado explícito (auditoría 3, P1 nº 7).

Pinea lo que la auditoría pedía medir:

- 0 proveedores sin ficha: cada clave del registro de salud en vivo
  (``data_source_health``) tiene ficha en el inventario, y cada ficha
  con circuito declarado existe en ese registro.
- 0 respuestas vacías indistinguibles de proveedor caído: la búsqueda
  universal marca ``vector_status=unavailable:<tipo>`` cuando Qdrant
  cae (antes el fail-open dejaba ``available`` con cero filas).
- 0 datos sin marca de antigüedad: ``ProviderOutcome`` exige fecha
  para servir último dato bueno, y ``stale_label`` nunca presenta un
  dato sin fecha como fresco.

Hermético: sin red, sin Qdrant real, sin Redis. El test de la búsqueda
usa SQLite en memoria como los bordes de universal search.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Tenant
from app.models.entities import Base
from app.providers.degradation import (
    ProviderOutcome,
    ProviderStatus,
    outcome_for_search,
    stale_label,
)
from app.providers.registry import (
    PROVIDER_INVENTORY,
    get_provider,
    providers_without_fallback,
    providers_without_health_circuit,
    validate_inventory,
)
from app.services.data_source_health import DataSourceHealthRegistry
from app.services.universal_search_service import UniversalSearchService


def test_inventario_valido() -> None:
    assert validate_inventory() == []


def test_sin_claves_duplicadas() -> None:
    keys = [card.key for card in PROVIDER_INVENTORY]
    assert len(keys) == len(set(keys))


def test_toda_ficha_con_circuito_existe_en_salud() -> None:
    registry = DataSourceHealthRegistry()
    for card in PROVIDER_INVENTORY:
        if card.health_key is not None:
            assert card.health_key in registry.sources, card.key


def test_toda_fuente_de_salud_tiene_ficha() -> None:
    registry = DataSourceHealthRegistry()
    keys = {card.key for card in PROVIDER_INVENTORY}
    missing = sorted(set(registry.sources) - keys)
    assert missing == []


def test_pendientes_de_alta_en_salud_declarados() -> None:
    # Los huecos conocidos no se esconden: la ficha existe con
    # health_key=None y este test pinea la lista para que dar de alta
    # un circuito sea quitar una fila, no descubrir el hueco.
    # bde/ine/esma_firds dados de alta en salud en P4 (circuito existe
    # aunque su flag siga apagado: la caída deja de ser invisible).
    assert {card.key for card in providers_without_health_circuit()} == {
        "marketstack",
        "fr_inpi",  # solo CLI con activación expresa; sin trabajadores ni sondeo
        "gleif",  # testigo LEI bajo demanda en ESEF; sin circuito propio aún
        "llm",
    }


def test_sin_fallback_declarado_explicitamente() -> None:
    # «ninguno» es una respuesta válida y explícita, no un olvido: las
    # fichas sin respaldo existen y se listan (el punto ciego medible).
    sin_respaldo = {card.key for card in providers_without_fallback()}
    assert "fmp" in sin_respaldo
    assert "finnhub" in sin_respaldo
    assert len(sin_respaldo) > 0


def test_get_provider_y_areas() -> None:
    assert get_provider("gdelt") is not None
    assert get_provider("gdelt").area == "noticias"
    assert get_provider("no_existe") is None
    assert get_provider("nyfed").health_key == "nyfed"


def test_readme_lista_todas_las_fichas() -> None:
    readme = Path(__file__).resolve().parents[2] / "docs" / "providers" / "README.md"
    assert readme.is_file()
    text = readme.read_text(encoding="utf-8")
    missing = [card.key for card in PROVIDER_INVENTORY if f"`{card.key}`" not in text]
    assert missing == []


# ------------------------------------------------------- degradado explícito


def test_outcome_sin_evidencia_no_es_caida() -> None:
    outcome = outcome_for_search("qdrant", rows=[], error=None)
    assert outcome.status is ProviderStatus.OK
    assert outcome.served_from == "live"
    assert "sin evidencia" in outcome.detail


def test_outcome_con_error_es_caida() -> None:
    outcome = outcome_for_search("qdrant", rows=[], error=("QdrantError", "connection refused"))
    assert outcome.status is ProviderStatus.DOWN
    assert outcome.is_down
    assert outcome.served_from == "none"
    assert "sin dato (proveedor caído)" in outcome.describe()


def test_outcome_con_filas_es_ok() -> None:
    outcome = outcome_for_search("qdrant", rows=[{"id": 1}], error=None)
    assert outcome.status is ProviderStatus.OK


def test_ultimo_dato_bueno_sin_fecha_no_se_sirve() -> None:
    with pytest.raises(ValueError):
        ProviderOutcome(
            provider_key="kraken_market",
            status=ProviderStatus.DOWN,
            served_from="last_good",
            as_of=None,
        )


def test_ultimo_dato_bueno_lleva_fecha_visible() -> None:
    outcome = ProviderOutcome(
        provider_key="kraken_market",
        status=ProviderStatus.DOWN,
        served_from="last_good",
        as_of=datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
        detail="ticker en vivo no disponible",
    )
    assert "2026-12-10" in outcome.describe()
    assert "proveedor caído" in outcome.describe()


def test_stale_label_sin_fecha_nunca_es_fresco() -> None:
    assert stale_label(None) == "sin fecha"


def test_describe_ok_en_vivo_no_es_sin_dato() -> None:
    # Regresión auditoría 3: OK/live con filas describía «sin dato».
    outcome = outcome_for_search("qdrant", rows=[{"id": 1}], error=None)
    assert outcome.describe() == "en vivo"


def test_describe_sin_evidencia_no_es_caida() -> None:
    outcome = outcome_for_search("qdrant", rows=[], error=None)
    assert outcome.describe() == "sin evidencia"
    assert "caído" not in outcome.describe()


def test_describe_last_good_con_fecha_en_estados_aceptados() -> None:
    # Un último dato bueno SIEMPRE muestra su fecha, sea cual sea el
    # estado: sin fecha sería indistinguible de un dato fresco.
    casos = {
        ProviderStatus.DEGRADED: "proveedor degradado",
        ProviderStatus.STALE: "desactualizado",
        ProviderStatus.UNKNOWN: "estado del proveedor desconocido",
        ProviderStatus.DOWN: "proveedor caído",
    }
    for status, nota in casos.items():
        outcome = ProviderOutcome(
            provider_key="p",
            status=status,
            served_from="last_good",
            as_of=datetime(2026, 12, 10, tzinfo=UTC),
        )
        texto = outcome.describe()
        assert "último dato bueno de 2026-12-10" in texto, (status, texto)
        assert nota in texto, (status, texto)
        assert "sin dato" not in texto, (status, texto)


def test_describe_unknown_no_afirma_caida() -> None:
    outcome = ProviderOutcome(
        provider_key="fmp",
        status=ProviderStatus.UNKNOWN,
        served_from="none",
    )
    assert "proveedor caído" not in outcome.describe()
    assert "desconocido" in outcome.describe()


def test_describe_stale_no_es_en_vivo() -> None:
    outcome = ProviderOutcome(
        provider_key="fmp",
        status=ProviderStatus.STALE,
        served_from="live",
        as_of=datetime(2026, 12, 1, tzinfo=UTC),
    )
    assert "en vivo" not in outcome.describe()
    assert "desactualizado" in outcome.describe()


def test_describe_no_filtra_excepcion_cruda() -> None:
    # El detalle diagnóstico (excepción) no se interpola en la línea visible.
    outcome = outcome_for_search(
        "qdrant", rows=[], error=("QdrantError", "token=secreto123")
    )
    assert "token=secreto123" not in outcome.describe()
    assert "QdrantError" not in outcome.describe()
    assert "sin dato (proveedor caído)" in outcome.describe()


def test_stale_label_fecha_futura_no_es_hoy() -> None:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    assert stale_label(datetime(2026, 12, 20, 9, 0, tzinfo=UTC), now=now) == (
        "dato de 2026-12-20 (fecha futura)"
    )


def test_stale_label_edad_en_dias() -> None:
    now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    assert stale_label(datetime(2026, 12, 11, 9, 0, tzinfo=UTC), now=now) == "dato de 2026-12-11 (hoy)"
    assert stale_label(datetime(2026, 12, 10, 9, 0, tzinfo=UTC), now=now) == (
        "dato de 2026-12-10 (hace 1 día)"
    )
    assert stale_label(datetime(2026, 12, 1, 9, 0, tzinfo=UTC), now=now) == (
        "dato de 2026-12-01 (hace 10 días)"
    )


# --------------------------------- fail-closed del RAG legacy en la búsqueda


def test_busqueda_marca_caida_de_qdrant_en_lugar_de_available_vacio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin raise_on_error el except de la búsqueda era código muerto.

    RAGIndex.search con su default fail-open devolvía [] con warning y
    vector_status quedaba en "available" con cero filas: indistinguible
    de «sin evidencia». Con fail-closed la caída llega al except y se
    marca unavailable:<tipo> con modo lexical_only.
    """
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        tenant = Tenant(external_id="tenant-proveedores", name="Tenant Proveedores")
        db.add(tenant)
        db.flush()
        db.info["tenant_id"] = tenant.id

        class _RagCaido:
            def search(self, query, *, ticker=None, limit=30, tenant_id=None, raise_on_error=False):
                raise RuntimeError("Qdrant caído (simulado)")

        monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
        monkeypatch.setattr("app.services.rag.RAGIndex", _RagCaido)

        response = UniversalSearchService().search(db, "termino")

        assert response["retrieval"]["vector_status"] == "unavailable:RuntimeError"
        assert response["retrieval"]["mode"] == "lexical_only"
        assert response["results"] == []
