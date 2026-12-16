"""Canal firmado scheduler→Next (BCT-05): firma, tick de proyeccion y comparacion en sombra."""

import json
from types import SimpleNamespace

import httpx
import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import CommunityProfile, Tenant
from app.services.community_alias_sync import (
    run_community_alias_sync,
    shadow_compare_community_aliases,
    sync_signature,
)

SECRET = "test-sync-secret-0123456789abcdef0123456789"


def settings(**overrides):
    base = dict(community_alias_sync_enabled=True, community_alias_sync_secret=SECRET,
                community_alias_sync_base_url="http://frontend.test", app_url="")
    base.update(overrides)
    return SimpleNamespace(**base)


def seed(engine):
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="actor-a", name="A")
    db.add(tenant)
    db.flush()
    db.add(CommunityProfile(tenant_id=tenant.id, user_id="actor-a", username="luz_3", bio="Bio A"))
    db.commit()
    return db


def test_signature_matches_next_verifier_cross_language_vector():
    # Mismo vector fijado en tests/unit/auth/community-alias-sync.test.ts.
    body = b'{"action":"pull","limit":20}'
    assert sync_signature(SECRET, "1765834800", "aa11bb22cc33dd44ee55ff6600112233", body) == (
        "8925b0934fdfd96ee4fe2145a06005a36b3c9634cc3238e010ca513527d141a8"
    )


def test_disabled_or_misconfigured_channel_skips_without_http():
    assert run_community_alias_sync(None, settings(community_alias_sync_enabled=False)) == {"skipped": True}
    assert run_community_alias_sync(None, settings(community_alias_sync_secret="short")) == {"skipped": True}
    assert shadow_compare_community_aliases(None, settings(community_alias_sync_enabled=False)) == {"skipped": True}


def test_sync_applies_only_verified_deliveries_and_acks_after_sql_commit():
    engine = sa.create_engine("sqlite://")
    db = seed(engine)
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        # La firma viaja en cabeceras y cubre timestamp+nonce+cuerpo.
        assert request.headers["x-gerarai-sync-signature"] == sync_signature(
            SECRET,
            request.headers["x-gerarai-sync-timestamp"],
            request.headers["x-gerarai-sync-nonce"],
            request.content,
        )
        if payload["action"] == "pull":
            return httpx.Response(200, json={
                "oldestPendingMs": 12,
                "deliveries": [
                    {"eventId": "a" * 24 + ":1", "ownerId": "actor-a", "ownerRevision": 1,
                     "alias": "luz_3", "slotVersion": 1},
                    {"eventId": "b" * 24 + ":1", "ownerId": "actor-b", "ownerRevision": 1,
                     "alias": "otro", "slotVersion": 2},
                    {"eventId": "c" * 24 + ":1", "ownerId": "actor-a", "ownerRevision": 0,
                     "alias": "roto", "slotVersion": 3},
                ],
            })
        if payload["action"] == "ack":
            return httpx.Response(200, json={"completed": len(payload["eventIds"])})
        raise AssertionError(payload)

    client = httpx.Client(base_url="http://frontend.test", transport=httpx.MockTransport(handler))
    result = run_community_alias_sync(db, settings(), client=client)
    assert result["applied"] == 1 and result["failed"] == 1 and result["acked"] == 1
    assert calls[-1] == {"action": "ack", "eventIds": ["a" * 24 + ":1"]}
    from app.models.entities import CommunityAliasProjection
    projection = db.query(CommunityAliasProjection).one()
    assert (projection.alias, projection.slot_version) == ("luz_3", 1)
    assert db.get(CommunityProfile, 1).bio == "Bio A"  # la proyeccion no toca el perfil
    engine.dispose()


def test_shadow_compare_reports_mismatch_and_unverified_without_writing():
    engine = sa.create_engine("sqlite://")
    db = seed(engine)
    db.add(Tenant(external_id="actor-b", name="B"))
    db.flush()
    tenant_b = db.query(Tenant).filter_by(external_id="actor-b").one()
    db.add_all([
        CommunityProfile(tenant_id=tenant_b.id, user_id="actor-b", username="mar", bio="B"),
        CommunityProfile(tenant_id=tenant_b.id, user_id="actor-c", username="viejo", bio="C"),
        CommunityProfile(tenant_id=tenant_b.id, user_id="actor-d", username="~parked-XYZ", bio="D"),
    ])
    db.commit()

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["action"] == "verify"
        assert payload["aliases"] == ["luz_3", "mar", "viejo"]  # "~parked-XYZ" no viaja al verify
        return httpx.Response(200, json={"bindings": [
            {"alias": "luz_3", "ownerId": "actor-a", "ownerRevision": 1, "slotVersion": 1},
            {"alias": "mar", "ownerId": "actor-otro", "ownerRevision": 4, "slotVersion": 9},
        ]})

    client = httpx.Client(base_url="http://frontend.test", transport=httpx.MockTransport(handler))
    result = shadow_compare_community_aliases(db, settings(), client=client)
    assert result == {"skipped": False, "checked": 4, "matches": 1, "mismatches": 1, "unverified": 2, "non_alias_rows": 1}
    # Sin escrituras: ninguna proyeccion creada por la comparacion.
    from app.models.entities import CommunityAliasProjection
    assert db.query(CommunityAliasProjection).count() == 0
    engine.dispose()
