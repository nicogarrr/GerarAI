"""Afirmaciones y pruebas de investigacion (/api/memory).

- ``confidence`` (afirmacion, prueba, seccion de tesis): 1.5 o -3 se guardaban
  como confianza (Numeric(5, 4) los admite) y 50 solo lo paraba Postgres con
  un «fuera de rango» generico. Ahora es 0..1 con 422 que nombra el campo.
- Una afirmacion (o un cambio de tesis) de la empresa A se podia anclar a una
  tesis de la empresa B; al contradecirla, el cambio mezclaba las dos. Ahora 422.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import ClaimEvidence, Company, Document, DocumentChunk, Tenant
from app.models.entities import ThesisVersion
from tests.auth_helpers import auth_settings, signed_request

SECRET = "memory-claims-validation-test-secret-32ch"


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setattr(
        auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET)
    )
    init_db()
    suffix = uuid4().hex[:6].upper()
    tenant_ext = f"memclaim-{suffix}"
    with SessionLocal() as db:
        tenant = Tenant(external_id=tenant_ext, name="Memory claims")
        db.add(tenant)
        companies = [
            Company(ticker=f"MC{suffix}{n}", name=f"Empresa {n}", exchange="NASDAQ", currency="USD",
                    sector="Test", industry="Test", company_type="standard",
                    valuation_model="standard_dcf")
            for n in ("A", "B")
        ]
        db.add_all(companies)
        db.commit()
        db.info["tenant_id"] = tenant.id
        thesis_b = ThesisVersion(
            tenant_id=tenant.id, company_id=companies[1].id, version=1, status="draft",
            thesis_markdown="# B", executive_summary="B", rating="watch",
        )
        db.add(thesis_b)
        db.commit()
        ids = {
            "a": companies[0].id, "b": companies[1].id, "ticker": companies[0].ticker,
            "thesis_b": thesis_b.id, "tenant": tenant.id,
        }
    client = TestClient(main.app)

    def call(method: str, path: str, body=None, *, params=None):
        return signed_request(
            client, SECRET, tenant_ext, "memclaim-user", method, path, json_body=body, params=params
        )

    return call, ids


def test_confianza_fuera_de_0_1_es_422(env) -> None:
    call, ids = env
    for bad in (50, -3, 1.5):
        res = call("POST", "/api/memory/claims",
                   {"company_id": ids["a"], "statement": "Margen estable", "confidence": bad})
        assert res.status_code == 422, (bad, res.status_code, res.text)
    ok = call("POST", "/api/memory/claims",
              {"company_id": ids["a"], "statement": "Margen estable", "confidence": 0.9})
    assert ok.status_code == 200, ok.text
    claim_id = ok.json()["id"]
    for bad in (12, -0.1):
        res = call("POST", f"/api/memory/claims/{claim_id}/evidence",
                   {"summary": "dato", "confidence": bad})
        assert res.status_code == 422, (bad, res.status_code, res.text)
    good = call("POST", f"/api/memory/claims/{claim_id}/evidence",
                {"summary": "dato", "confidence": 1})
    assert good.status_code == 200, good.text


def test_afirmacion_no_se_ancla_a_la_tesis_de_otra_empresa(env) -> None:
    call, ids = env
    res = call("POST", "/api/memory/claims",
               {"company_id": ids["a"], "thesis_version_id": ids["thesis_b"],
                "statement": "Crece en Europa"})
    assert res.status_code == 422, res.text
    same = call("POST", "/api/memory/claims",
                {"company_id": ids["b"], "thesis_version_id": ids["thesis_b"],
                 "statement": "Crece en Europa"})
    assert same.status_code == 200, same.text
    assert same.json()["thesis_version_id"] == ids["thesis_b"]


def test_cambio_de_tesis_no_mezcla_versiones_de_otra_empresa(env) -> None:
    call, ids = env
    for field in ("from_version_id", "to_version_id"):
        res = call("POST", "/api/memory/thesis/changes",
                   {"company_id": ids["a"], field: ids["thesis_b"], "summary": "Cambio manual"})
        assert res.status_code == 422, (field, res.status_code, res.text)
    ok = call("POST", "/api/memory/thesis/changes",
              {"company_id": ids["b"], "to_version_id": ids["thesis_b"], "summary": "Cambio manual"})
    assert ok.status_code == 200, ok.text


def test_seccion_de_tesis_con_confianza_fuera_de_rango_es_422(env) -> None:
    call, ids = env
    from app.core.database import SessionLocal as _S
    from app.models import Company as _C

    with _S() as db:
        ticker_b = db.get(_C, ids["b"]).ticker
    path = f"/api/memory/thesis/{ticker_b}/versions/{ids['thesis_b']}/sections"
    bad = call("POST", path, {"section_key": "riesgos", "title": "Riesgos", "confidence": 25})
    assert bad.status_code == 422, bad.text
    ok = call("POST", path, {"section_key": "riesgos", "title": "Riesgos", "confidence": 0.6})
    assert ok.status_code == 200, ok.text


def test_published_thesis_and_system_sections_cannot_be_manually_edited(env) -> None:
    call, ids = env
    from app.core.database import SessionLocal as _S
    from app.models import Company as _C

    with _S() as db:
        ticker_b = db.get(_C, ids["b"]).ticker
        pub = ThesisVersion(
            tenant_id=db.get(ThesisVersion, ids["thesis_b"]).tenant_id,
            company_id=ids["b"],
            version=2,
            status="published",
            thesis_markdown="# Pub",
            executive_summary="Pub",
            rating="buy",
        )
        db.add(pub)
        db.commit()
        pub_id = pub.id

    res_pub = call(
        "POST",
        f"/api/memory/thesis/{ticker_b}/versions/{pub_id}/sections",
        {"section_key": "riesgos", "title": "Riesgos", "body": "Editado a mano"},
    )
    assert res_pub.status_code == 409, res_pub.text

    for sys_key in ("approval", "thesis_debate", "narrative_deep"):
        res_sys = call(
            "POST",
            f"/api/memory/thesis/{ticker_b}/versions/{ids['thesis_b']}/sections",
            {"section_key": sys_key, "title": "Sistema", "body": "Editado a mano"},
        )
        assert res_sys.status_code == 409, (sys_key, res_sys.text)


@pytest.fixture
def fragment(env):
    call, ids = env
    claim = call(
        "POST", "/api/memory/claims",
        {"company_id": ids["a"], "statement": "Las ventas subieron un 15 %."},
    )
    assert claim.status_code == 200
    with SessionLocal() as db:
        db.info["tenant_id"] = ids["tenant"]
        document = Document(
            tenant_id=ids["tenant"], company_id=ids["a"], title="Informe anual",
            source_type="sec_filing", source_url="https://example.test/filing",
            published_at=datetime(2026, 2, 1, tzinfo=UTC),
        )
        db.add(document)
        db.flush()
        first, second = [
            DocumentChunk(tenant_id=ids["tenant"], document_id=document.id, chunk_index=i, text=text)
            for i, text in enumerate((
                "En 2025, las ventas\n  subieron un 15 %.",
                "El margen fue del 30 %.",
            ))
        ]
        db.add_all([first, second])
        db.commit()
        return call, claim.json()["id"], ids["tenant"], document.id, first.id, second.id


@pytest.mark.parametrize("kind", ["supports", "contradicts", "supersedes"])
def test_cita_de_otro_fragmento_no_cambia_la_afirmacion(fragment, kind):
    call, claim_id, _, _, first, _ = fragment
    path = f"/api/memory/claims/{claim_id}"
    result = call("POST", f"{path}/evidence", {
        "document_chunk_id": first, "summary": "Otra sección",
        "quote": "El margen fue del 30 %.", "evidence_type": kind,
    })
    assert result.status_code == 422
    current = call("GET", path).json()
    assert current["status"] == "unverified"
    assert current["evidence"] == []


@pytest.mark.parametrize(("link", "expected"), [
    ("https://example.test/other", "https://example.test/filing"),
    ("https://example.test/filing#page=5", "https://example.test/filing#page=5"),
])
def test_cita_del_fragmento_con_saltos_abre_el_documento_real(fragment, link, expected):
    call, claim_id, _, doc_id, first, _ = fragment
    path = f"/api/memory/claims/{claim_id}"
    result = call("POST", f"{path}/evidence", {
        "document_chunk_id": first, "summary": "Ventas anuales",
        "quote": "las ventas subieron un 15 %.", "source_url": link,
    })
    assert result.status_code == 200, result.text
    current = call("GET", path).json()
    assert current["status"] == "supported"
    for row in (result.json(), current["evidence"][0]):
        assert row["document_id"] == doc_id
        assert row["document_chunk_id"] == first
        assert row["document_title"] == "Informe anual"
        assert datetime.fromisoformat(row["document_published_at"]) == datetime(2026, 2, 1, tzinfo=UTC)
        assert row["source_url"] == expected
        assert row["core"] and row["verification"] == "verificada"


def test_cita_heredada_no_se_verifica_con_texto_de_otro_fragmento(fragment):
    call, claim_id, tenant, doc_id, first, second = fragment
    with SessionLocal() as db:
        db.info["tenant_id"] = tenant
        for chunk_id in (first, second):
            db.add(ClaimEvidence(
                tenant_id=tenant, claim_id=claim_id, document_id=doc_id,
                document_chunk_id=chunk_id, source_url="https://example.test/other",
                summary="Margen", quote="El margen fue del 30 %.",
                metadata_={"core": True, "period": "FY2025", "currency": "USD"},
            ))
        db.commit()
    detail = call("GET", f"/api/memory/claims/{claim_id}").json()
    listed = next(c for c in call("GET", "/api/memory/claims").json() if c["id"] == claim_id)
    for claim in (detail, listed):
        by_id = {row["document_chunk_id"]: row for row in claim["evidence"]}
        assert not by_id[first]["core"]
        assert by_id[first]["verification"] == "sin_verificar"
        assert by_id[first]["missing"] == ["cita_exacta"]
        assert by_id[second]["core"]
        assert by_id[second]["period"] == "FY2025"
        assert by_id[second]["currency"] == "USD"
        assert by_id[second]["source_url"] == "https://example.test/filing"


@pytest.mark.parametrize("include_superseded", [False, True])
def test_claims_por_ticker_distingue_signos_y_divisas_antes_de_paginar(env, include_superseded):
    call, ids = env
    path = "/api/memory/claims"
    created = []
    for statement in ("Margen: +15 %", "Margen: -15 %", "Caja: 5 €", "Caja: 5 $", "Caja: 5 $"):
        response = call("POST", path, {"company_id": ids["a"], "statement": statement})
        assert response.status_code == 200, response.text
        created.append(response.json()["id"])

    params = {"ticker": ids["ticker"], "include_superseded": include_superseded, "limit": 2}
    pages = []
    for page in (1, 2, 3):
        response = call("GET", path, params={**params, "page": page})
        assert response.status_code == 200, response.text
        pages.append([claim["id"] for claim in response.json()])
    assert [len(page) for page in pages] == [2, 2, 0]
    assert set(pages[0] + pages[1]) == {*created[:3], created[4]}


@pytest.mark.parametrize(("first", "second", "same"), [
    ("Deuda: −5 %", "DEUDA -5%.", True),
    ("Deuda: ＋5 %", "Deuda: +5%", True),
    ("Caja: 5 €", "CAJA  5€.", True),
    ("Precio: 5 GBp", "Precio: 5 GBX", True),
    ("Beneficio: −5 %", "Beneficio: 5 %", False),
    ("Margen: 1,500 %", "Margen: 1.500 %", False),
    ("Rentabilidad: 5 %", "Rentabilidad: 5 ‰", False),
    ("Precio: 5 GBP", "Precio: 5 GBp", False),
    ("Margen: < 5 %", "Margen: > 5 %", False),
    ("Resultado: (5)", "Resultado: 5", False),
    ("Creció en España.", "CRECIÓ en España!", True),
])
def test_claims_conserva_diferencias_economicas_y_prefiere_la_copia_con_pruebas(
    env, first, second, same
):
    call, ids = env
    path = "/api/memory/claims"
    original = call("POST", path, {"company_id": ids["a"], "statement": first})
    assert original.status_code == 200
    evidence = call("POST", f"{path}/{original.json()['id']}/evidence", {"summary": "Dato"})
    assert evidence.status_code == 200
    duplicate = call("POST", path, {"company_id": ids["a"], "statement": second})
    assert duplicate.status_code == 200
    response = call("GET", path, params={"ticker": ids["ticker"]})
    assert response.status_code == 200
    assert {row["statement"] for row in response.json()} == ({first} if same else {first, second})
