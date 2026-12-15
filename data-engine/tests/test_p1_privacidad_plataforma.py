"""P1 plataforma/privacidad: export, documentos compartidos, avisos, logs, MCP."""
import json
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.core.log_redaction import redact
from app.models import ApiKey, Tenant, ThesisSocialNotification
from app.services.knowledge_library_service import KnowledgeLibraryService
from app.services.privacy_service import EXPORT_TABLES, PrivacyService


def test_api_keys_exported_without_hash_and_notifications_scrubbed(monkeypatch):
    assert "api_keys" in {key for key, _ in EXPORT_TABLES}
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(PrivacyService, "_audit", lambda *a, **kw: None)
    with Session(engine) as db:
        tenant = Tenant(external_id="p1-export", name="Tenant")
        db.add(tenant)
        db.flush()
        db.info["tenant_id"] = tenant.id
        db.info["user_id"] = "u1"
        db.add(ApiKey(
            tenant_id=tenant.id, user_id="u1", name="mi clave",
            prefix="gerar_live_abcd1234", key_hash="h" * 64,
            scopes=["research:read"], rate_limit_per_minute=60,
        ))
        db.add(ThesisSocialNotification(
            tenant_id=tenant.id, user_id="u1", kind="author_comment",
            dedup_key="author_comment:99",
            title="@otra comento la tesis", body="texto de otra persona",
        ))
        db.flush()
        data = PrivacyService().export_account(db)
    assert data["api_keys"][0]["prefix"] == "gerar_live_abcd1234"
    assert data["api_keys"][0]["scopes"] == ["research:read"]
    dumped = json.dumps(data)
    assert "h" * 64 not in dumped
    assert "key_hash" not in dumped
    assert "texto de otra persona" not in dumped
    assert "@otra" not in dumped
    assert data["thesis_social_notifications"][0]["kind"] == "author_comment"


def test_shared_document_dict_hides_private_metadata():
    doc = SimpleNamespace(
        id=7, tenant_id=2, collection_id=3, title="Tesis", author="Autora",
        document_type="own_thesis", source_url=None, publication_date=None,
        language="es", status="ready", checksum="c" * 64, ticker="ACME",
        metadata_={
            "visibility": "community",
            "filename": "privado-nico.pdf",
            "original_filename": "privado-nico.pdf",
            "parser": "interno",
            "review": {"note": "privado"},
            "subscription": {"subscribed": True},
            "monetization": {"price_cents": 500, "stripe": "secreto"},
            "upload": {"version": 2, "version_group_id": 7, "is_latest": True,
                       "original_filename": "privado-nico.pdf", "format": "pdf"},
        },
        created_at=None,
    )
    shared = KnowledgeLibraryService.document_dict(
        doc, shared=True, viewer_tenant_id=1)
    dumped = json.dumps(shared, default=str)
    for forbidden in ("privado-nico", "secreto", "c" * 64, "interno"):
        assert forbidden not in dumped
    assert shared["collection_id"] is None
    assert shared["original_filename"] is None
    assert shared["review"] is None
    assert shared["monetization"] == {"price_cents": 500}
    assert shared["metadata"] == {"visibility": "community"}
    # El autor si ve su metadata completa en el mismo catalogo.
    own = KnowledgeLibraryService.document_dict(
        doc, shared=True, viewer_tenant_id=2)
    assert own["original_filename"] == "privado-nico.pdf"


def test_log_redaction_own_token_shapes():
    line = ("GET /s/gts_abcDEF1234567890 lista gls_xyzABC1234567890 "
            "clave gerar_live_0123456789abcdef fin")
    out = redact(line)
    for secret in ("gts_abcDEF", "gls_xyzABC", "gerar_live_0123"):
        assert secret not in out
    assert out.count("[REDACTED]") >= 3


def test_mcp_rate_limit_map_is_bounded():
    from fastapi import HTTPException

    from app.api.routes import mcp_readonly as mcp

    mcp._rate_hits.clear()
    try:
        for i in range(8192):
            mcp._enforce_rate_limit(f"ip:10.0.{i // 256}.{i % 256}", 300)
        assert len(mcp._rate_hits) == 8192
        try:
            mcp._enforce_rate_limit("ip:192.0.2.1", 300)
            raise AssertionError("una clave nueva debio esperar (429)")
        except HTTPException as exc:
            assert exc.status_code == 429
        assert len(mcp._rate_hits) == 8192
    finally:
        mcp._rate_hits.clear()


def test_error_reporting_redacts_share_token_in_path():
    """BPS-03: ni la transaccion del DSN ni la ruta persistida llevan el token."""
    from app.core import error_reporting as er

    try:
        raise ValueError("boom")
    except ValueError as exc:
        event = er.build_event(
            exc, ref="r", method="GET",
            path="/s/gts_abcDEF1234567890", environment="test",
        )
    assert "gts_abcDEF" not in event["transaction"]

    calls = []
    settings = type("S", (), {
        "error_tracking_dsn": None, "error_events_enabled": True,
        "error_tracking_environment": "test", "app_env": "test",
    })()
    try:
        raise ValueError("boom")
    except ValueError as exc:
        er.report_exception(
            exc, ref="r", method="GET", path="/l/gls_xyzABC1234567890",
            settings=settings, recorder=lambda **kw: calls.append(kw),
        )
    assert calls and "gls_xyzABC" not in (calls[0]["route"] or "")
