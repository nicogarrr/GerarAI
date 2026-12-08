"""OpenFIGI con clave de tenant (BYOK pieza 6c).

Con clave de tenant: esa clave (header X-OPENFIGI-APIKEY) y el bucket de
cuota de ESA clave (la cuota es por API key: la misma clave en dos
tenants comparte bucket; dos claves distintas jamas se mezclan). Sin
clave de tenant: conector anonimo con bucket propio por instancia, como
antes. La cache sigue por instancia (el mapeo ISIN->FIGI es dato publico
identico para todos). La clave nunca aparece en el indice del bucket.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models.entities import Tenant
from app.services import tenant_provider_settings_service as provider_svc
from app.services.connectors import openfigi as of

SECRET = "openfigi-tenant-test-secret-with-32-chars"
TENANT_KEY = "openfigi-clave-del-tenant-0001"


def _crypto_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret=SECRET,
        llm_settings_encryption_key="y" * 40,
    )


@pytest.fixture(autouse=True)
def _clean_limiters():
    of._LIMITERS_BY_KEY.clear()
    yield
    of._LIMITERS_BY_KEY.clear()


def _tenant_with_key(monkeypatch, key: str | None = TENANT_KEY) -> int:
    init_db()
    monkeypatch.setenv("LLM_SETTINGS_ENCRYPTION_KEY", "y" * 40)
    from app.core.config import get_settings

    get_settings.cache_clear()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"of-{uuid4().hex[:8]}", name="of", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        if key is not None:
            provider_svc.save_key(db, tid, "openfigi", key, _crypto_settings())
        db.commit()
        return tid


def test_sin_clave_tenant_conector_anonimo_con_bucket_propio(monkeypatch) -> None:
    tid = _tenant_with_key(monkeypatch, None)
    with SessionLocal() as db:
        c1 = of.client_for_tenant(db, tid)
        c2 = of.client_for_tenant(db, tid)
    assert c1.api_key is None
    assert c1._headers() == {}
    # Sin clave el comportamiento es el de siempre: bucket por instancia.
    assert c1.limiter is not c2.limiter
    assert of._LIMITERS_BY_KEY == {}


def test_con_clave_tenant_clave_y_bucket_de_la_clave(monkeypatch) -> None:
    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        c1 = of.client_for_tenant(db, tid)
        c2 = of.client_for_tenant(db, tid)
    assert c1.api_key == TENANT_KEY
    assert c1._headers() == {of.OPENFIGI_API_KEY_HEADER: TENANT_KEY}
    # El bucket se indexa por hash de la clave: dos conectores del mismo
    # tenant comparten la cuota de su clave.
    assert c1.limiter is c2.limiter
    index = of._limiter_key(TENANT_KEY)
    assert c1.limiter is of._LIMITERS_BY_KEY[index]
    assert TENANT_KEY not in index


def test_dos_claves_no_comparten_bucket_y_misma_clave_si(monkeypatch) -> None:
    t1 = _tenant_with_key(monkeypatch, "openfigi-clave-uno-1111")
    t2 = _tenant_with_key(monkeypatch, "openfigi-clave-dos-2222")
    t3 = _tenant_with_key(monkeypatch, "openfigi-clave-uno-1111")
    with SessionLocal() as db1, SessionLocal() as db2, SessionLocal() as db3:
        c1 = of.client_for_tenant(db1, t1)
        c2 = of.client_for_tenant(db2, t2)
        c3 = of.client_for_tenant(db3, t3)
    assert c1.limiter is not c2.limiter
    # La cuota es por API key: la misma clave en dos tenants, un bucket.
    assert c1.limiter is c3.limiter


def test_script_enrich_usa_la_clave_del_tenant(monkeypatch, tmp_path) -> None:
    """Consumidor real: sync_instruments --tenant-id paga con la clave del tenant."""
    import scripts.sync_instruments as sync_mod

    tid = _tenant_with_key(monkeypatch)
    seen: list[str | None] = []

    def fake_map(self, value, *, id_type="ID_ISIN", exch_code=None):
        seen.append(self.api_key)
        return {"status": "error", "identifier": value, "matches": [], "error": "off"}

    monkeypatch.setattr(of.OpenFIGIConnector, "map_identifier", fake_map)
    rows = [{"isin": "US0378331005", "figi": None}]
    with SessionLocal() as db:
        enriched = sync_mod.enrich_figi_openfigi(rows, db=db, tenant_id=tid)
    assert enriched == 0
    assert seen == [TENANT_KEY]


def test_script_enrich_sin_tenant_usa_api_key_argumento(monkeypatch) -> None:
    import scripts.sync_instruments as sync_mod

    seen: list[str | None] = []

    def fake_map(self, value, *, id_type="ID_ISIN", exch_code=None):
        seen.append(self.api_key)
        return {"status": "error", "identifier": value, "matches": [], "error": "off"}

    monkeypatch.setattr(of.OpenFIGIConnector, "map_identifier", fake_map)
    rows = [{"isin": "US0378331005", "figi": None}]
    sync_mod.enrich_figi_openfigi(rows, api_key="openfigi-clave-plataforma-0")
    assert seen == ["openfigi-clave-plataforma-0"]


def test_script_enrich_tenant_sin_clave_cae_a_la_global(monkeypatch) -> None:
    """Decision de Main: --tenant-id de un tenant SIN clave propia cae a
    OPENFIGI_API_KEY (coherente con resolve_provider_key)."""
    import scripts.sync_instruments as sync_mod

    tid = _tenant_with_key(monkeypatch, None)
    seen: list[str | None] = []

    def fake_map(self, value, *, id_type="ID_ISIN", exch_code=None):
        seen.append(self.api_key)
        return {"status": "error", "identifier": value, "matches": [], "error": "off"}

    monkeypatch.setattr(of.OpenFIGIConnector, "map_identifier", fake_map)
    rows = [{"isin": "US0378331005", "figi": None}]
    with SessionLocal() as db:
        sync_mod.enrich_figi_openfigi(rows, db=db, tenant_id=tid, api_key="openfigi-clave-global-env")
    assert seen == ["openfigi-clave-global-env"]


def test_sync_pasa_tenant_y_db_al_enriquecido(monkeypatch, tmp_path) -> None:
    """El cableado de sync(): la rama con tenant abre sesion y pasa tenant_id."""
    from datetime import date
    from pathlib import Path

    import scripts.sync_instruments as sync_mod

    fixture = Path("tests/fixtures/instruments/equities_sample.csv")
    llamadas: list[dict] = []

    def fake_enrich(rows, *, api_key=None, requests_per_minute=25, db=None, tenant_id=None):
        llamadas.append({"db": db, "tenant_id": tenant_id})
        return 0

    monkeypatch.setattr(sync_mod, "enrich_figi_openfigi", fake_enrich)
    stats = sync_mod.sync(
        csv_paths=[fixture],
        data_dir=tmp_path,
        as_of=date(2026, 10, 1),
        dry_run=True,
        enrich_openfigi=True,
        tenant_id=7,
    )
    assert stats["dry_run"] is True
    assert len(llamadas) == 1
    assert llamadas[0]["tenant_id"] == 7
    assert llamadas[0]["db"] is not None


def test_main_pasa_tenant_id_a_sync(monkeypatch) -> None:
    """El cableado de main(): --tenant-id llega a sync()."""
    import scripts.sync_instruments as sync_mod

    capturado: dict = {}

    def fake_sync(**kwargs):
        capturado.update(kwargs)
        return {
            "source_base_url": "x",
            "as_of": "2026-10-01",
            "files": [],
            "raw": 0,
            "valid": 0,
            "skipped_invalid": 0,
            "enriched_openfigi": 0,
            "inserted": 0,
            "updated": 0,
            "dry_run": True,
        }

    monkeypatch.setattr(sync_mod, "sync", fake_sync)
    rc = sync_mod.main(["--csv", "dummy.csv", "--enrich-openfigi", "--tenant-id", "7"])
    assert rc == 0
    assert capturado["tenant_id"] == 7


def test_main_sin_tenant_id_pasa_none(monkeypatch) -> None:
    import scripts.sync_instruments as sync_mod

    capturado: dict = {}

    def fake_sync(**kwargs):
        capturado.update(kwargs)
        return {
            "source_base_url": "x",
            "as_of": "2026-10-01",
            "files": [],
            "raw": 0,
            "valid": 0,
            "skipped_invalid": 0,
            "enriched_openfigi": 0,
            "inserted": 0,
            "updated": 0,
            "dry_run": True,
        }

    monkeypatch.setattr(sync_mod, "sync", fake_sync)
    rc = sync_mod.main(["--csv", "dummy.csv"])
    assert rc == 0
    assert capturado["tenant_id"] is None


def test_script_enrich_tenant_con_clave_gana_a_la_global(monkeypatch) -> None:
    """Tenant CON clave propia Y OPENFIGI_API_KEY presentes: gana la del tenant."""
    import scripts.sync_instruments as sync_mod

    tid = _tenant_with_key(monkeypatch)
    seen: list[str | None] = []

    def fake_map(self, value, *, id_type="ID_ISIN", exch_code=None):
        seen.append(self.api_key)
        return {"status": "error", "identifier": value, "matches": [], "error": "off"}

    monkeypatch.setattr(of.OpenFIGIConnector, "map_identifier", fake_map)
    rows = [{"isin": "US0378331005", "figi": None}]
    with SessionLocal() as db:
        sync_mod.enrich_figi_openfigi(rows, db=db, tenant_id=tid, api_key="openfigi-clave-global-env")
    assert seen == [TENANT_KEY]
