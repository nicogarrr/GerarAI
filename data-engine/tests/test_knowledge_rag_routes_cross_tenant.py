"""Bateria: rutas de knowledge-rag (/sources) entre tenants a nivel de ruta.

list_sources no lleva filtro explicito de tenant: depende del criterio ORM
de TenantOwned. Estas sondas lo ejercitan con actores firmados, que es donde
importa. El pipeline RAG ya tiene cobertura de aislamiento a nivel de
servicio (test_knowledge_rag_pipeline.py: publico cruza por diseño, privado
se queda); aqui se cubre la LISTA y la lectura por id, que no tenian sonda
firmada de dos tenants.

Sondas:
1. GET /api/knowledge-rag/sources: B solo ve su fuente; la de A (marcador)
   no aparece. Contiene-en-A primero.
2. GET /api/knowledge-rag/sources/{id de A} como B: 404.

Mutantes nombrados muertos (aplicados y verificados en rojo):
- M-list: select de list_sources con include_all_tenants=True -> B ve la
  fuente de A: sonda 1 roja.
- M-get: db.get sustituido por select con include_all_tenants=True -> B lee
  la fuente de A por id: sonda 2 roja.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

import main
from app.api.routes import knowledge_rag as rag_routes
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Tenant
from app.models.knowledge_rag import KnowledgeRagSource
from tests.auth_helpers import auth_settings, signed_request
from tests.test_cross_tenant_probes import _no_network

SECRET = "knowledge-rag-xtenant-secret-with-32-chars!"


@pytest.fixture()
def world(monkeypatch):
    _no_network(monkeypatch)
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    # La feature RAG va con flag de runtime; en las sondas basta con que la
    # puerta este abierta (no se ingesta ni se vectoriza nada).
    monkeypatch.setattr(rag_routes.runtime, "require_enabled", lambda *a, **k: None)
    suffix = uuid4().hex[:8]
    client = TestClient(main.app)

    def call(tenant: str, method: str, path: str, json_body=None):
        return signed_request(
            client,
            SECRET,
            f"{tenant}-{suffix}",
            f"user-{tenant}-{suffix}",
            method,
            path,
            json_body=json_body,
        )

    for who in ("a", "b"):
        assert call(who, "GET", "/api/alerts/rules").status_code == 200

    sources = {}
    with SessionLocal() as db:
        for name in ("a", "b"):
            tenant = db.scalar(select(Tenant).where(Tenant.external_id == f"{name}-{suffix}"))
            assert tenant is not None
            db.info["tenant_id"] = tenant.id
            source = KnowledgeRagSource(
                sha256=f"sha-{name}-{suffix}",
                title=f"Fuente privada {name} {suffix}",
                source_uri=f"file:///inbox/{name}-{suffix}.txt",
                filename=f"{name}-{suffix}.txt",
                language="es",
                doc_type="book",
                corpus="evergreen",
                rights="own",
            )
            db.add(source)
            db.flush()
            sources[name] = source.id
        db.commit()
    return call, sources, suffix


# 1. La lista de B no contiene la fuente de A (marcador), y la de A si (para
# que la ausencia en B pruebe algo).
def test_sources_list_solo_las_propias(world):
    call, _sources, suffix = world
    own = call("a", "GET", "/api/knowledge-rag/sources")
    assert own.status_code == 200, own.text
    assert f"Fuente privada a {suffix}" in own.text

    listed_b = call("b", "GET", "/api/knowledge-rag/sources")
    assert listed_b.status_code == 200, listed_b.text
    assert f"Fuente privada b {suffix}" in listed_b.text
    assert f"Fuente privada a {suffix}" not in listed_b.text


# 2. B pide la fuente de A por id: 404.
def test_source_ajena_por_id_es_404(world):
    call, sources, _suffix = world
    assert call("a", "GET", f"/api/knowledge-rag/sources/{sources['a']}").status_code == 200
    res_b = call("b", "GET", f"/api/knowledge-rag/sources/{sources['a']}")
    assert res_b.status_code == 404, res_b.text


@pytest.mark.parametrize("operator_token", ["", "b" * 32])
def test_signed_tenants_cannot_register_server_files(world, monkeypatch, tmp_path, operator_token):
    call, _, _ = world
    settings = SimpleNamespace(
        knowledge_rag_ingest_operator_token=SecretStr(operator_token),
        knowledge_rag_inbox_dir=tmp_path,
        knowledge_rag_max_file_mb=1,
    )
    monkeypatch.setattr(rag_routes.runtime, "require_enabled", lambda: settings)

    def no_disk_access(*args, **kwargs):
        pytest.fail("An ordinary tenant request must not reach inbox resolution")

    monkeypatch.setattr(rag_routes, "resolve_inbox_path", no_disk_access)
    payload = {
        "path": "fixture.txt",
        "title": "Fixture",
        "source_uri": "https://example.invalid/fixture",
        "language": "es",
        "doc_type": "book",
    }
    for who in ("a", "b"):
        before = call(who, "GET", "/api/knowledge-rag/sources").json()
        denied = call(who, "POST", "/api/knowledge-rag/sources", json_body=payload)
        assert denied.status_code == 403
        assert call(who, "GET", "/api/knowledge-rag/sources").json() == before
