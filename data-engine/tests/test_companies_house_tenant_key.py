"""Companies House con clave de tenant (BYOK pieza 6b).

Con clave de tenant: esa clave (BasicAuth) y la ventana de cuota de ESA
clave (la cuota de 600 req / 5 min es por API key: la misma clave en dos
tenants comparte ventana; dos claves distintas jamas se mezclan). La
cache de grupos va por namespace de tenant: los datos pagados por un
tenant no se sirven a otro. Sin clave de tenant: cliente global y ventana
compartida, como antes.
"""

from __future__ import annotations

import base64
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models.entities import Tenant
from app.services import companies_house_evidence as evidence
from app.services import tenant_provider_settings_service as provider_svc
from app.services.connectors import companies_house as ch

SECRET = "ch-tenant-test-secret-with-at-least-32-chars"
TENANT_KEY = "ch-clave-del-tenant-0001"
PLATFORM_KEY = "ch-clave-plataforma-0000"


def _basic_header(api_key: str) -> str:
    return "Basic " + base64.b64encode(f"{api_key}:".encode()).decode()


def _crypto_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        research_auth_secret=SECRET,
        llm_settings_encryption_key="y" * 40,
    )


def _tenant_with_key(monkeypatch, key: str = TENANT_KEY) -> int:
    init_db()
    monkeypatch.setenv("LLM_SETTINGS_ENCRYPTION_KEY", "y" * 40)
    from app.core.config import get_settings

    get_settings.cache_clear()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"ch-{uuid4().hex[:8]}", name="ch", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        provider_svc.save_key(db, tid, "companies_house", key, _crypto_settings())
        db.commit()
        return tid


def test_sin_clave_tenant_cliente_global_y_ventana_compartida(monkeypatch) -> None:
    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"ch-{uuid4().hex[:8]}", name="ch", status="active")
        db.add(tenant)
        db.flush()
        tid = tenant.id
        db.commit()
    monkeypatch.setattr(ch, "client_from_settings", lambda **kw: ch.CompaniesHouseClient(PLATFORM_KEY))
    client = ch.client_for_tenant(SessionLocal(), tid)
    assert client._auth._auth_header == _basic_header(PLATFORM_KEY)
    assert client._window is ch._WINDOW
    client2 = ch.client_for_tenant(SessionLocal(), tid)
    assert client2._window is ch._WINDOW


def test_con_clave_tenant_clave_y_cuota_propias(monkeypatch) -> None:
    tid = _tenant_with_key(monkeypatch)
    with SessionLocal() as db:
        client = ch.client_for_tenant(db, tid)
    assert client is not None
    assert client._auth._auth_header == _basic_header(TENANT_KEY)
    assert client._window is not ch._WINDOW
    # La ventana se indexa por hash de la clave (la cuota es por API key).
    window_key = ch._window_key(TENANT_KEY)
    assert client._window is ch._WINDOWS_BY_KEY[window_key]
    assert TENANT_KEY not in window_key


def test_dos_tenants_no_comparten_ventana_ni_cache(monkeypatch) -> None:
    t1 = _tenant_with_key(monkeypatch, "ch-clave-tenant-uno-1111")
    t2 = _tenant_with_key(monkeypatch, "ch-clave-tenant-dos-2222")
    with SessionLocal() as db1, SessionLocal() as db2:
        c1 = ch.client_for_tenant(db1, t1)
        c2 = ch.client_for_tenant(db2, t2)
    assert c1._window is not c2._window


def test_misma_clave_en_dos_tenants_comparte_ventana(monkeypatch) -> None:
    """La cuota es por API key: la misma clave en dos tenants, una ventana."""
    t1 = _tenant_with_key(monkeypatch, "ch-clave-compartida-3333")
    t2 = _tenant_with_key(monkeypatch, "ch-clave-compartida-3333")
    with SessionLocal() as db1, SessionLocal() as db2:
        c1 = ch.client_for_tenant(db1, t1)
        c2 = ch.client_for_tenant(db2, t2)
    assert c1._window is c2._window


def test_cache_de_grupos_por_namespace(monkeypatch) -> None:
    evidence._CACHE.clear()
    tid = _tenant_with_key(monkeypatch)

    class FakeCH:
        def __init__(self, tag):
            self.tag = tag

        async def aclose(self):
            return None

    hechas = []

    async def fake_group_accounts(client, **kwargs):
        hechas.append(client.tag)
        return {"status": "ok", "members": []}

    monkeypatch.setattr(evidence, "group_accounts", fake_group_accounts)
    monkeypatch.setattr(evidence, "_run_sync", lambda fn: __import__("asyncio").run(fn()))

    monkeypatch.setattr(
        "app.services.connectors.companies_house.client_from_settings",
        lambda **kw: FakeCH("plataforma"),
    )
    monkeypatch.setattr(
        "app.services.connectors.companies_house.client_for_tenant",
        lambda db, tenant, **kw: FakeCH("tenant"),
    )

    evidence.collect_group_accounts("Holding X", db=None)  # plataforma
    with SessionLocal() as db:
        evidence.collect_group_accounts("Holding X", db=db, tenant=tid)  # tenant
    with SessionLocal() as db:
        evidence.collect_group_accounts("Holding X", db=db, tenant=tid)  # cache tenant
    evidence.collect_group_accounts("Holding X", db=None)  # cache plataforma
    assert hechas == ["plataforma", "tenant"]
    namespaces = {k[0] for k in evidence._CACHE}
    assert "platform" in namespaces
    assert provider_svc.tenant_key_namespace(tid, TENANT_KEY) in namespaces
    assert TENANT_KEY not in repr(evidence._CACHE.keys())
    evidence._CACHE.clear()


# --- v3 (A5): cableado de tesis, last4, ciclo de vida del cliente ---


def test_tesis_pasa_db_y_tenant_a_collect(monkeypatch) -> None:
    """T1-T3: la ruta de tesis reenvia db y el tenant de la request."""
    from app.services.thesis_evidence_service import ThesisEvidenceService

    capturado: dict = {}

    def fake_collect(name, hints, *, client=None, people=(), db=None, tenant=None):
        capturado.update(db=db, tenant=tenant, name=name)
        return None

    monkeypatch.setattr(evidence, "collect_group_accounts", fake_collect)
    db = MagicMock()
    db.info = {"tenant_id": 42}
    company = SimpleNamespace(name="Holding X")
    service = object.__new__(ThesisEvidenceService)
    out = service._fetch_uk_group(company, ["hint"], ["persona"], db=db)
    assert out is None
    assert capturado["db"] is db
    assert capturado["tenant"] == 42
    assert capturado["name"] == "Holding X"


def test_claves_con_mismo_last4_tienen_ventanas_distintas(monkeypatch) -> None:
    """W5: la ventana se indexa por hash de TODA la clave, no por last4."""
    k1 = "ch-clave-aaaa-0000-1234"
    k2 = "ch-clave-bbbb-1111-1234"
    assert k1[-4:] == k2[-4:]
    t1 = _tenant_with_key(monkeypatch, k1)
    t2 = _tenant_with_key(monkeypatch, k2)
    with SessionLocal() as db1, SessionLocal() as db2:
        c1 = ch.client_for_tenant(db1, t1)
        c2 = ch.client_for_tenant(db2, t2)
    assert c1._window is not c2._window


class _FakeClientCerrable:
    def __init__(self) -> None:
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


async def _group_accounts_ok(client, **kwargs):
    return {"status": "ok", "members": []}


def test_cliente_inyectado_no_resuelve_clave_ni_se_cierra(monkeypatch) -> None:
    """E4: con client inyectado, ni resolve_provider_key ni aclose."""
    evidence._CACHE.clear()
    tid = _tenant_with_key(monkeypatch)

    def boom(*args, **kwargs):
        raise AssertionError("no debe resolver clave con client inyectado")

    monkeypatch.setattr(provider_svc, "resolve_provider_key", boom)
    monkeypatch.setattr(evidence, "group_accounts", _group_accounts_ok)
    fake = _FakeClientCerrable()
    with SessionLocal() as db:
        out = evidence.collect_group_accounts("Holding Y", client=fake, db=db, tenant=tid)
    assert out["status"] == "ok"
    assert fake.closed is False


def test_cliente_interno_de_tenant_se_cierra_y_cachea_por_namespace(monkeypatch) -> None:
    """E5: el cliente creado dentro (tenant) se cierra; la cache es del tenant."""
    evidence._CACHE.clear()
    tid = _tenant_with_key(monkeypatch)
    fake = _FakeClientCerrable()
    monkeypatch.setattr(ch, "client_for_tenant", lambda db, tenant: fake)
    monkeypatch.setattr(evidence, "group_accounts", _group_accounts_ok)
    with SessionLocal() as db:
        out = evidence.collect_group_accounts("Holding Z", db=db, tenant=tid)
    assert out["status"] == "ok"
    assert fake.closed is True
    namespace = provider_svc.tenant_key_namespace(tid, TENANT_KEY)
    assert any(key[0] == namespace for key in evidence._CACHE)


def test_cliente_interno_de_plataforma_se_cierra(monkeypatch) -> None:
    """E5: el cliente de plataforma creado dentro tambien se cierra."""
    evidence._CACHE.clear()
    fake = _FakeClientCerrable()
    monkeypatch.setattr(ch, "client_from_settings", lambda **kw: fake)
    monkeypatch.setattr(evidence, "group_accounts", _group_accounts_ok)
    out = evidence.collect_group_accounts("Holding W")
    assert out["status"] == "ok"
    assert fake.closed is True
