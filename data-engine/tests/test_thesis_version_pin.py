"""Pruebas minimas de las 3 prioridades Research OS (PDF 14-dic-2026).

1. Aprobar la version exacta vista: v13 tras abrir v12 -> confirmar v12 da
   409, no publica v13 ni deja auditoria extra; confirmar la vigente si
   registra el evento con el principal autenticado. Historial y enlace
   publico muestran version/resultado/fecha sin actor.
2. Paquete privado verificable fijado a una version publicada: anadir una
   fuente en v13 no altera el paquete de v12, cambiar un archivo rompe el
   verificador, un segundo usuario no obtiene el ZIP y la fuente restringida
   sale solo como referencia.
3. «Que cambio y por que» antes de regenerar: una rectificacion material
   avisa y marca la afirmacion obsoleta; la traduccion del pasaje y un
   cambio cosmetico no. Sin LLM: comparacion determinista de hechos
   oficiales reportados contra la foto de la version publicada.
"""

from __future__ import annotations

import io
import json
import zipfile
from decimal import Decimal
from unittest import mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.core.database  # noqa: F401  (registra el criteria de tenant)
from app.api.routes.thesis import (
    ThesisApproveRequest,
    approve_thesis,
    thesis_change_preview,
    thesis_history,
    thesis_version_package,
)
from app.models.entities import (
    AuditLog,
    Base,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    FinancialFact,
    FundamentalModelVersion,
    SourceAudit,
    Tenant,
    ThesisVersion,
)
from app.services.obsidian_export import verify_version_package
from app.services.thesis_share_service import create_link, public_payload
from app.services.thesis_version_pin import snapshot_official_facts


@pytest.fixture(autouse=True)
def _no_knowledge_sync():
    with mock.patch(
        "app.services.thesis_knowledge_sync.sync_thesis_knowledge",
        return_value={"status": "indexed"},
    ):
        yield


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    tenant = Tenant(external_id="owner", name="Owner", status="active")
    other = Tenant(external_id="other", name="Other", status="active")
    company = Company(
        ticker="PIN", name="Pin Co", exchange="NASDAQ", currency="USD",
        sector="s", industry="i", company_type="standard",
        valuation_model="standard_dcf",
    )
    db.add_all([tenant, other, company])
    db.commit()
    db.info["tenant_id"] = tenant.id
    db.info["user_id"] = "user-autenticado"
    # Modelo publicable vigente: sin el, la puerta de publicacion retiene la
    # tesis publicada (paquete y enlace publico fallan cerrado, como en prod).
    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="test",
        algorithm_version="test", framework_key="dcf", horizon_years=10,
        status="ok", publishable=True, input_fingerprint="input-1",
        forecast_fingerprint="forecast", market_snapshot_fingerprint="market",
        valuation_snapshot_fingerprint="valuation",
    ))
    db.commit()
    return db, tenant, other, company


def _version(db, company, version, status="draft"):
    row = ThesisVersion(
        company_id=company.id, version=version, status=status,
        thesis_markdown=f"# Tesis v{version}\n\nTexto de la v{version}.",
        executive_summary=f"Resumen v{version}", rating="watch",
    )
    db.add(row)
    db.commit()
    return row


def _events(db):
    return db.scalars(select(AuditLog).order_by(AuditLog.id)).all()


# --- 1. Aprobar la version exacta vista ------------------------------------


def test_confirming_superseded_v12_409_publishes_nothing_no_extra_audit():
    db, _t, _o, company = _db()
    v12 = _version(db, company, 12)
    # La UI abre v12; entra v13 antes de confirmar.
    v13 = _version(db, company, 13)
    with pytest.raises(HTTPException) as exc:
        approve_thesis(
            "PIN",
            ThesisApproveRequest(decision="approved", thesis_version_id=v12.id),
            db=db,
        )
    assert exc.value.status_code == 409
    assert "stale" in exc.value.detail
    db.refresh(v12)
    db.refresh(v13)
    assert v12.status == "draft"
    assert v13.status == "draft"  # no se publico la nueva en su lugar
    assert _events(db) == []  # ni auditoria de una aprobacion no dada

    # Confirmar la vigente si publica y audita con el principal autenticado.
    result = approve_thesis(
        "PIN",
        ThesisApproveRequest(decision="approved", thesis_version_id=v13.id),
        db=db,
    )
    assert result["status"] == "published"
    assert result["version"] == 13
    (event,) = _events(db)
    assert event.action == "thesis.approve"
    assert event.resource_id == str(v13.id)
    assert event.user_id == "user-autenticado"
    assert event.after_state == {"status": "published", "version": 13, "via": "api"}


def test_approve_without_version_id_is_rejected_not_latest():
    with pytest.raises(ValidationError):
        ThesisApproveRequest.model_validate({"decision": "approved"})


def test_history_and_public_link_show_review_without_actor():
    db, _t, _o, company = _db()
    v12 = _version(db, company, 12)
    approve_thesis(
        "PIN",
        ThesisApproveRequest(decision="approved", thesis_version_id=v12.id),
        db=db,
    )
    history = thesis_history("PIN", db=db)
    (item,) = history["history"]
    assert item["version"] == 12
    assert item["review"]["result"] == "published"
    assert item["review"]["decided_at"]
    assert "user-autenticado" not in json.dumps(history)

    token, _link = create_link(db, v12)
    db.commit()
    public_db = Session(db.get_bind(), expire_on_commit=False)
    payload = public_payload(public_db, token)
    assert payload is not None
    assert payload["review"]["version"] == 12
    assert payload["review"]["result"] == "published"
    assert payload["review"]["decided_at"]
    assert "user-autenticado" not in json.dumps(payload)
    assert "actor" not in json.dumps(payload)


# --- 2. Paquete privado verificable fijado a una version --------------------


def _published_with_evidence(db, company):
    v12 = _version(db, company, 12, status="published")
    restricted = Document(
        company_id=company.id, title="Informe restringido", source_type="news",
        source_url="https://example.org/restringido", checksum="a" * 64,
        metadata_={"evidence_contract": {"rights": "unknown"}},
    )
    open_doc = Document(
        company_id=company.id, title="Filing abierto", source_type="sec",
        source_url="https://example.org/filing", checksum="b" * 64,
        metadata_={"evidence_contract": {"rights": "public_domain"}},
    )
    db.add_all([restricted, open_doc])
    db.flush()
    claim = Claim(
        company_id=company.id, thesis_version_id=v12.id,
        statement="Ingresos FY2025 de 100 USD", claim_type="revenue",
        status="supported", materiality_score=8,
        metadata_={
            "claim_value": 100.0, "claim_metric": "revenue",
            "claim_period": "FY2025", "claim_unit": "USD",
        },
    )
    orphan = Claim(
        company_id=company.id, thesis_version_id=v12.id,
        statement="Afirmacion antigua sin evidencia registrada",
        claim_type="thesis", status="unverified", materiality_score=8,
        metadata_={},
    )
    db.add_all([claim, orphan])
    db.flush()
    db.add_all([
        ClaimEvidence(
            claim_id=claim.id, document_id=restricted.id,
            source_url="https://example.org/restringido",
            summary="s", quote="EXTRACTO RESTRINGIDO QUE NO DEBE SALIR",
            source_tier="secondary",
        ),
        ClaimEvidence(
            claim_id=claim.id, document_id=open_doc.id,
            source_url="https://example.org/filing",
            summary="s", quote="Extracto en dominio publico",
            source_tier="primary",
        ),
    ])
    db.add(SourceAudit(
        thesis_version_id=v12.id, passed=True, source_coverage_score=90,
        unsupported_claims=[], weak_claims=[], data_conflicts=[],
        required_fixes=[],
    ))
    db.commit()
    return v12, claim


def _zip_json(content: bytes, suffix: str):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        name = next(n for n in archive.namelist() if n.endswith(suffix))
        return json.loads(archive.read(name))


def test_package_pinned_to_v12_restricted_reference_only_and_verifiable():
    db, _t, other, company = _db()
    v12, claim = _published_with_evidence(db, company)
    first = thesis_version_package("PIN", v12.id, db=db).body
    assert verify_version_package(first) == []

    # Una fuente nueva en v13 no altera el contenido verificado de v12.
    v13 = _version(db, company, 13, status="published")
    extra = Document(
        company_id=company.id, title="Fuente v13", source_type="sec",
        source_url="https://example.org/v13", metadata_={},
    )
    db.add(extra)
    db.flush()
    claim13 = Claim(
        company_id=company.id, thesis_version_id=v13.id,
        statement="Afirmacion v13", status="supported", metadata_={},
    )
    db.add(claim13)
    db.flush()
    db.add(ClaimEvidence(
        claim_id=claim13.id, document_id=extra.id, summary="s",
        quote="solo v13",
    ))
    db.commit()
    second = thesis_version_package("PIN", v12.id, db=db).body
    assert second == first

    with zipfile.ZipFile(io.BytesIO(first)) as archive:
        names = archive.namelist()
        blob = b"\n".join(archive.read(n) for n in names).decode()
    assert any(n.endswith("Tesis PIN v12.md") for n in names)
    assert "EXTRACTO RESTRINGIDO" not in blob
    assert "solo v13" not in blob
    assert "Extracto en dominio publico" in blob
    assert "https://example.org/restringido" in blob  # referencia permitida

    claims = _zip_json(first, "claims.json")["claims"]
    material = next(c for c in claims if c["id"] == claim.id)
    assert material["metric"] == "revenue"
    assert material["period"] == "FY2025"
    assert material["evidence"] == "registrada"
    orphan = next(c for c in claims if c["id"] != claim.id)
    assert orphan["evidence"] == "no registrada"  # no se reconstruye
    assert orphan["period"] == "no registrada"

    sources = _zip_json(first, "sources.json")["sources"]
    restricted = next(s for s in sources if s["rights"] == "unknown")
    assert restricted["excerpt"] is None
    assert restricted["url"] == "https://example.org/restringido"
    assert restricted["period"] == "FY2025"
    assert restricted["consulted_at"] != "no registrada"
    checks = _zip_json(first, "checks.json")
    assert checks["checks"]["source_audit"][0]["passed"] is True
    assert checks["review"]["version"] == 12

    manifest = _zip_json(first, "manifest.json")
    assert manifest["thesis_version_id"] == v12.id
    assert manifest["hash_algorithm"] == "sha256"
    assert {f["path"] for f in manifest["files"]} == {
        n for n in names if not n.endswith("manifest.json")
    }

    # Cambiar un archivo rompe el verificador.
    tampered = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(first)) as src, zipfile.ZipFile(
        tampered, "w"
    ) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name.endswith("claims.json"):
                data = data.replace(b"100", b"999")
            dst.writestr(name, data)
    assert verify_version_package(tampered.getvalue()) != []

    # Un segundo usuario no obtiene el ZIP.
    other_db = Session(db.get_bind(), expire_on_commit=False)
    other_db.info["tenant_id"] = other.id
    with pytest.raises(HTTPException) as exc:
        thesis_version_package("PIN", v12.id, db=other_db)
    assert exc.value.status_code == 404


def test_package_refuses_unpublished_version():
    db, _t, _o, company = _db()
    draft = _version(db, company, 1)
    with pytest.raises(HTTPException) as exc:
        thesis_version_package("PIN", draft.id, db=db)
    assert exc.value.status_code == 409


# --- 3. «Que cambio y por que» antes de regenerar ---------------------------


def _official_fact(db, company, value="100", period="FY2025", accession="acc-1"):
    fact = FinancialFact(
        company_id=company.id, metric="revenue", value=Decimal(value),
        unit="USD", period=period, source_type="SEC", is_reported=True,
        accession_number=accession,
    )
    db.add(fact)
    db.commit()
    return fact


def _published_with_snapshot(db, company):
    fact = _official_fact(db, company)
    v12 = _version(db, company, 12, status="published")
    claim = Claim(
        company_id=company.id, thesis_version_id=v12.id,
        statement="Ingresos FY2025 de 100 USD", status="supported",
        materiality_score=8,
        metadata_={
            "claim_value": 100.0, "claim_metric": "revenue",
            "claim_period": "FY2025", "claim_unit": "USD",
        },
    )
    db.add(claim)
    db.commit()
    assert snapshot_official_facts(db, v12) == 1
    db.commit()
    return v12, claim, fact


def test_preview_material_rectification_warns_and_marks_claim_stale():
    db, _t, _o, company = _db()
    _v12, claim, fact = _published_with_snapshot(db, company)
    fact.value = Decimal("120")  # rectificacion material del dato oficial
    db.commit()
    preview = thesis_change_preview("PIN", db=db)
    assert preview["baseline"] == "recorded"
    assert preview["material_change"] is True
    (change,) = preview["changes"]
    assert change["kind"] == "value"
    assert (change["before"], change["after"]) == (100.0, 120.0)
    assert change["affected_claim_ids"] == [claim.id]
    assert change["stale_claim_ids"] == [claim.id]
    assert preview["affected_claims"] == [
        {"id": claim.id, "statement": claim.statement, "stale": True}
    ]


def test_preview_translation_and_cosmetic_change_do_not_warn():
    db, _t, _o, company = _db()
    v12, claim, fact = _published_with_snapshot(db, company)
    # Traduccion del mismo pasaje: cambia el texto del documento/evidencia,
    # no el hecho oficial.
    doc = Document(
        company_id=company.id, title="Filing (traduccion)", source_type="sec",
        source_url="https://example.org/filing", metadata_={},
    )
    db.add(doc)
    db.flush()
    db.add(ClaimEvidence(
        claim_id=claim.id, document_id=doc.id, summary="s",
        quote="Revenue was 100 (translated passage)",
    ))
    fact.source_id = doc.id
    # Cambio cosmetico de valor por debajo de la tolerancia de deriva.
    fact.value = Decimal("100.1")
    db.commit()
    preview = thesis_change_preview("PIN", db=db)
    assert preview["material_change"] is False
    assert [c for c in preview["changes"] if c["material"]] == []
    assert preview["published_version"] == v12.version


def test_preview_new_period_and_source_change_are_listed():
    db, _t, _o, company = _db()
    _published_with_snapshot(db, company)
    _official_fact(db, company, value="130", period="FY2026", accession="acc-2")
    preview = thesis_change_preview("PIN", db=db)
    assert preview["material_change"] is True
    period = next(c for c in preview["changes"] if c["kind"] == "period")
    assert (period["before"], period["after"]) == ("FY2025", "FY2026")
    assert period["stale_claim_ids"]  # la afirmacion FY2025 queda obsoleta


def test_preview_without_snapshot_declares_not_recorded():
    db, _t, _o, company = _db()
    _official_fact(db, company)
    _version(db, company, 12, status="published")  # anterior a la foto
    preview = thesis_change_preview("PIN", db=db)
    assert preview["baseline"] == "not_recorded"
    assert preview["material_change"] is False
    assert preview["changes"] == []
