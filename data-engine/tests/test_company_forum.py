"""Contrato HTTP firmado del foro: sin cuenta real, posiciones, tesis ni red."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.company_forum import router
from app.core import auth, database
from app.models import (
    Company,
    CompanyForumSanction,
    CompanyPost,
    CompanyPostReport,
    CompanyPostVote,
    Tenant,
)
from app.services import company_forum as forum
from app.services import privacy_service as privacy
from tests.auth_helpers import auth_settings, bound_headers

SECRET = "forum-test" * 6
NVDA = "/api/discussion/NVDA/posts"
MSFT = "/api/discussion/MSFT/posts"
REVIEW = "/api/discussion/review"
HUB = "/api/discussion/hub"
TEXT = "¿El margen actual es sostenible si el coste de energía sube?"
REPLY = "Miraría antes el último flujo de caja de explotación."


@pytest.fixture
def sessions(monkeypatch):
    eng = sa.create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with eng.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(privacy, "SessionLocal", factory)
    monkeypatch.setattr(privacy, "engine", eng)
    monkeypatch.setattr(auth, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    monkeypatch.setattr(forum.community, "get_settings", lambda: SimpleNamespace(global_alert_owner_user_id="owner"))
    with factory() as db:
        db.add_all(Company(ticker=t, name=t, exchange="NASDAQ", company_type="operating",
                           valuation_model="standard_dcf") for t in ("NVDA", "MSFT"))
        db.commit()
    yield factory
    eng.dispose()


@pytest.fixture
def api(sessions):
    app = FastAPI()
    app.include_router(router, prefix="/api/discussion")
    with TestClient(app) as client:
        def request(path=NVDA, data=None, actor="account-a", *, alias="luz_3", tenant=None, method=None, params=None):
            method = method or ("GET" if data is None else "POST")
            body = json.dumps(data).encode() if data is not None else b""
            headers = {}
            if actor:
                headers = bound_headers(SECRET, tenant or actor, actor, method=method, path=path, body=body)
                if alias:
                    headers["X-CavaAI-Username"] = alias
                    headers["X-CavaAI-Username-Signature"] = auth.sign_username_identity(
                        SECRET, tenant_id=tenant or actor, user_id=actor, timestamp=headers["X-CavaAI-Timestamp"],
                        nonce=headers["X-CavaAI-Nonce"], username=alias,
                    )
            if data is not None:
                headers["Content-Type"] = "application/json"
            return client.request(method, path, headers=headers, content=body, params=params)
        yield request


def test_read_write_and_reply_without_thesis_or_position(api):
    assert api(actor=None).status_code == 401
    assert api(data={"body": TEXT}, actor=None).status_code == 401
    empty = api(alias=None)
    assert empty.headers["cache-control"] == "private, no-store"
    assert empty.json() == {"ticker": "NVDA", "parent": None, "posts": [], "next_before": None}
    assert api(data={"body": TEXT}, alias=None).status_code == 403
    assert api(data={"body": TEXT, "author": "otro"}).status_code == 422
    published = api(data={"body": TEXT})
    assert published.status_code == 201
    root = published.json()
    assert root["mine"] and root["author"] == "luz_3" and not root["can_report"]
    assert api(data={"body": TEXT}).status_code == 409
    assert api(MSFT).json()["posts"] == []
    assert api(MSFT, {"body": REPLY, "reply_to": root["id"]}).status_code == 404
    assert api(MSFT, params={"reply_to": root["id"]}).status_code == 404
    reply = api(data={"body": REPLY, "reply_to": root["id"]}, actor="account-b", alias="norte").json()
    assert reply["reply_to"] == {"id": root["id"], "body": TEXT, "author": "luz_3"}
    listing = api(actor="account-c", alias=None)
    assert not any(key in listing.text for key in ("account-", "tenant", "user_id", "email", "holder", "position"))
    first, second = listing.json()["posts"]
    assert first["author"] == "norte" and not first["mine"] and second["replies"] == 1
    thread = api(params={"reply_to": root["id"]}).json()
    assert thread["parent"] == reply["reply_to"] and [p["body"] for p in thread["posts"]] == [REPLY]


@pytest.mark.parametrize("body", ["", "  ", "x" * 281, "escribe a alguien@example.es", "https://example.com",
                                  "Mi teléfono es 600 000 000", "Rentabilidad garantizada", "<b>anuncio</b>"])
def test_same_plain_text_policy_as_thesis(api, body):
    assert api(data={"body": body}).status_code == 422
    assert not api().json()["posts"]


def test_only_the_author_can_erase_and_quotes_disappear(api, sessions):
    post_id = api(data={"body": TEXT}).json()["id"]
    path = f"{NVDA}/{post_id}"
    api(data={"body": REPLY, "reply_to": post_id}, actor="account-b", alias="norte")
    assert api(f"{MSFT}/{post_id}", method="DELETE").status_code == 404
    assert api(path, actor="account-b", method="DELETE").status_code == 404
    assert api(path, actor="account-b", tenant="account-a", method="DELETE").status_code == 404
    assert api(path, alias=None, method="DELETE").json() == {"deleted": True}
    assert api(data={"body": REPLY, "reply_to": post_id}).status_code == 404
    feed = api().json()
    assert len(feed["posts"]) == 1 and feed["posts"][0]["is_reply"] and feed["posts"][0]["reply_to"] is None
    with sessions() as db:
        row = db.get(CompanyPost, post_id)
        assert not row.body and not row.author_username


def test_reporting_is_idempotent_and_owner_is_the_pair(api):
    post_id = api(data={"body": TEXT}).json()["id"]
    path = f"{NVDA}/{post_id}/report"
    moderate = f"/api/discussion/posts/{post_id}/moderate"
    reason = {"reason": "spam"}
    assert api(path, reason).status_code == 403
    assert api(f"{MSFT}/{post_id}/report", reason, "account-b").status_code == 404
    assert api(path, {"reason": "inventado"}, "account-b").status_code == 422
    assert api(path, reason, "account-b").json() == {"duplicate": False, "hidden": False}
    assert api(path, reason, "account-b").json()["duplicate"]
    assert api(actor="account-b").json()["posts"][0]["reported"]
    assert api(REVIEW, actor="account-b").status_code == 403
    assert api(REVIEW, actor="owner", tenant="other").status_code == 403
    assert api(moderate, {"action": "remove"}, "account-b").status_code == 403
    assert api(REVIEW, actor="owner").json()["items"][0]["reports"] == {"spam": 1}
    api(data={"body": REPLY, "reply_to": post_id}, actor="account-e", alias="norte")
    assert not api(path, reason, "account-c").json()["hidden"]
    assert api(path, reason, "account-d").json()["hidden"]
    assert api().json()["posts"][1]["hidden"]
    other = api(actor="account-e").json()["posts"]
    assert len(other) == 1 and other[0]["reply_to"] is None
    assert api(data={"body": REPLY, "reply_to": post_id}).status_code == 404
    assert api(moderate, {"action": "restore"}, "owner").json()["status"] == "visible"
    assert api(REVIEW, actor="owner").json()["items"] == []
    assert not api(path, reason, "account-f").json()["hidden"]
    assert api(moderate, {"action": "remove"}, "owner").json()["status"] == "removed"
    assert api(moderate, {"action": "restore"}, "owner").status_code == 404
    assert len(api().json()["posts"]) == 1


def test_hidden_post_can_still_be_moderated_after_reporters_leave(api, sessions):
    post_id = api(data={"body": TEXT}).json()["id"]
    for actor in ("support-a", "support-b", "support-c"):
        api(f"{NVDA}/{post_id}/report", {"reason": "abuso"}, actor)
    with sessions.begin() as db:
        db.execute(sa.delete(CompanyPostReport).where(CompanyPostReport.post_id == post_id))
    assert api(actor="visitor").json()["posts"] == []
    pending = api(REVIEW, actor="owner").json()["items"][0]
    assert pending["id"] == post_id and pending["reports"] == {}
    assert api(f"/api/discussion/posts/{post_id}/moderate", {"action": "restore"}, "owner").status_code == 200
    assert api(actor="visitor").json()["posts"][0]["id"] == post_id


def test_keyset_no_gaps_and_quota_after_deleting(api, monkeypatch):
    monkeypatch.setattr(forum, "PAGE_SIZE", 2)
    monkeypatch.setattr(forum, "MAX_POSTS_PER_DAY", 3)
    ids = [api(data={"body": f"{TEXT} {i}"}).json()["id"] for i in range(3)]
    feed = api().json()
    assert [p["id"] for p in feed["posts"]] == ids[:0:-1]
    api(data={"body": REPLY}, actor="account-b")
    next_page = api(params={"before": feed["next_before"]}).json()
    assert [p["id"] for p in next_page["posts"]] == [ids[0]] and next_page["next_before"] is None
    api(f"{NVDA}/{ids[0]}", method="DELETE")
    assert api(MSFT, {"body": REPLY}).status_code == 429
    assert api(params={"before": 0}).status_code == 422


def test_export_and_account_erasure_leave_no_other_authors_or_copied_text(api, sessions, monkeypatch):
    parent = api(data={"body": TEXT}).json()["id"]
    api(data={"body": REPLY, "reply_to": parent}, actor="account-b", alias="norte")
    api(f"{NVDA}/{parent}/report", {"reason": "otro"}, "account-b")
    monkeypatch.setattr(privacy.DocumentStore, "delete_tenant_prefix", lambda *args: 0)
    monkeypatch.setattr(privacy.RAGIndex, "delete_tenant_points", lambda *args: 0)
    monkeypatch.setattr(privacy.PrivacyService, "_delete_knowledge_vectors", staticmethod(lambda tid: 0))
    monkeypatch.setattr(privacy, "purge_llm_response_cache", lambda **kw: 0)
    with sessions() as db:
        db.info.update(tenant_id=db.scalar(sa.select(Tenant.id).where(Tenant.external_id == "account-a")),
                       user_id="account-a")
        service = privacy.PrivacyService()
        exported = service.export_account(db)
        assert [p["body"] for p in exported["company_posts"]] == [TEXT]
        assert not exported["company_post_reports"]
        service.delete_account(db, confirmation=privacy.DELETE_CONFIRMATION)
    reply = api(actor="account-b").json()["posts"][0]
    assert reply["body"] == REPLY and reply["is_reply"] and reply["reply_to"] is None
    with sessions() as db:
        assert db.get(CompanyPost, parent) is None
        assert db.scalar(sa.select(CompanyPostReport.id)) is None


def test_migration_additive_and_non_destructive(sessions):
    path = Path(__file__).parents[1] / "alembic/versions/0180_company_forum.py"
    spec = importlib.util.spec_from_file_location("forum_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sessions.begin() as db:
        conn = db.connection()
        migration.op = Operations(MigrationContext.configure(conn))
        migration.downgrade()
        migration.upgrade()
        migration.upgrade()
        for model in (CompanyPost, CompanyPostReport):
            table = model.__table__
            # 0184 añade thesis_version_id/evidence_url sobre el esquema 0180.
            assert set(table.c.keys()) - {"thesis_version_id", "evidence_url"} == {c["name"] for c in sa.inspect(conn).get_columns(table.name)}
            assert {i.name for i in table.indexes} - {"ix_company_posts_thesis_version_id"} == {i["name"] for i in sa.inspect(conn).get_indexes(table.name)}
        actor = Tenant(external_id="account-test")
        db.add(actor)
        db.flush()
        db.info.update(tenant_id=actor.id, user_id="account-test")
        # Esquema 0180 (sin columnas 0184): insertar sin pasar por el modelo.
        conn.exec_driver_sql(
            "INSERT INTO company_posts (tenant_id, user_id, company_id, is_reply,"
            " author_username, body, status, created_at, updated_at) VALUES"
            " (?, 'account-test', 1, 0, 'norte', ?, 'visible',"
            " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)", (actor.id, TEXT))
        with pytest.raises(RuntimeError, match="publicaciones"):
            migration.downgrade()
        assert db.scalar(sa.select(CompanyPost.body)) == TEXT


def test_hub_aggregates_followed_active_and_recent_without_hidden(api, sessions):
    assert api(HUB, actor=None).status_code == 401
    empty = api(HUB, alias=None)
    assert empty.headers["cache-control"] == "private, no-store"
    assert empty.json() == {
        "recent": [], "active": [], "followed": [], "followed_recent": [], "leaders": [],
        "me": {"points": 0, "level": "miembro", "posts": 0, "suspended_until": None},
    }
    root = api(data={"body": TEXT}).json()
    api(data={"body": REPLY, "reply_to": root["id"]}, actor="account-b", alias="norte")
    api(MSFT, {"body": "¿Qué dato cambiaría tu opinión sobre MSFT?"}, actor="account-b", alias="norte")
    hub = api(HUB, actor="account-c", alias=None, params={"tickers": "NVDA,ZZZZ"}).json()
    assert [p["ticker"] for p in hub["recent"]] == ["MSFT", "NVDA", "NVDA"]
    assert hub["recent"][1]["is_reply"] and not any(p["mine"] for p in hub["recent"])
    assert hub["active"][0] == {
        "ticker": "NVDA", "posts_30d": 2, "authors_30d": 2,
        "last_at": hub["active"][0]["last_at"],
    }
    assert [(f["ticker"], f["posts_30d"], f["posts_total"]) for f in hub["followed"]] == [("NVDA", 2, 2)]
    # Seguimiento: solo comentarios de tus seguidas, del más reciente al más antiguo.
    assert [p["ticker"] for p in hub["followed_recent"]] == ["NVDA", "NVDA"]
    assert hub["followed_recent"][0]["is_reply"]
    assert not any(key in str(hub) for key in ("account-", "tenant", "user_id", "email"))
    # Oculto por reportes: fuera del hub aunque siga visible para su autor.
    for actor in ("account-c", "account-d", "account-e"):
        api(f"{NVDA}/{root['id']}/report", {"reason": "spam"}, actor=actor, alias=actor[-1] * 3)
    hub = api(HUB, params={"tickers": "NVDA"}).json()
    assert [p["id"] for p in hub["recent"]] == [root["id"] + 2, root["id"] + 1]
    assert [p["id"] for p in hub["followed_recent"]] == [root["id"] + 1]
    assert hub["followed"][0]["posts_total"] == 1
    assert api(HUB, params={"tickers": "no es ticker"}).status_code == 422
    assert api(HUB, params={"tickers": ",".join(f"T{i}" for i in range(51))}).status_code == 422


def test_helpful_votes_build_reputation_and_hub(api):
    post_id = api(data={"body": TEXT}).json()["id"]
    helpful = f"{NVDA}/{post_id}/helpful"
    assert api(helpful, {}, actor=None).status_code == 401
    assert api(helpful, {}).status_code == 403  # propio
    assert api(f"{MSFT}/{post_id}/helpful", {}, "account-b").status_code == 404
    assert api(helpful, {}, "account-b").json() == {"helpful": 1, "voted": True}
    api(helpful, {}, "account-c")
    feed = api(actor="account-b").json()["posts"][0]
    assert feed["helpful"] == 2 and feed["voted"]
    assert feed["author_points"] == 2 and feed["author_level"] == "miembro"
    # Alternar retira el voto y la reputación derivada baja sola.
    assert api(helpful, {}, "account-b").json() == {"helpful": 1, "voted": False}
    api(helpful, {}, "account-b")
    hub = api(HUB).json()
    assert hub["recent"][0]["ticker"] == "NVDA" and hub["recent"][0]["helpful"] == 2
    assert hub["recent"][0]["author_points"] == 2
    assert hub["active"][0]["ticker"] == "NVDA" and hub["active"][0]["posts_30d"] == 1
    assert hub["leaders"] == [{"author": "luz_3", "points": 2, "level": "miembro",
                               "posts": 1, "mine": True}]
    assert hub["me"] == {"points": 2, "level": "miembro", "posts": 1,
                         "suspended_until": None}
    assert not any(key in api(HUB, actor="account-b").text
                   for key in ("account-", "tenant", "user_id", "email"))
    # Ocultar la publicación retira sus votos de la reputación y del hub.
    for actor in ("support-a", "support-b", "support-c"):
        api(f"{NVDA}/{post_id}/report", {"reason": "spam"}, actor)
    hub = api(HUB).json()
    assert hub["recent"] == [] and hub["leaders"] == [] and hub["me"]["points"] == 0


def test_suspend_removes_post_and_pauses_author(api, sessions):
    post_id = api(data={"body": TEXT}).json()["id"]
    api(f"{NVDA}/{post_id}/helpful", {}, "account-b")
    api(f"{NVDA}/{post_id}/report", {"reason": "abuso"}, "account-b")
    item = api(REVIEW, actor="owner").json()["items"][0]
    assert item["author"] == "luz_3" and item["author_points"] == 1
    assert item["author_removed"] == 0 and item["suspended_until"] is None
    moderate = f"/api/discussion/posts/{post_id}/moderate"
    assert api(moderate, {"action": "suspend"}, "account-b").status_code == 403
    result = api(moderate, {"action": "suspend"}, "owner").json()
    assert result["status"] == "removed" and result["suspended_until"]
    assert api().json()["posts"] == []
    # En pausa: no publica ni responde, pero sí lee; el hub se lo dice.
    assert api(data={"body": REPLY}).status_code == 423
    assert api(HUB).json()["me"]["suspended_until"] == result["suspended_until"]
    assert api(actor="account-b").status_code == 200
    # Otra cuenta no hereda la pausa.
    assert api(data={"body": REPLY}, actor="account-b", alias="norte").status_code == 201
    # Al vencer la pausa puede volver a publicar.
    with sessions.begin() as db:
        sanction = db.scalar(sa.select(CompanyForumSanction))
        sanction.until = sanction.created_at
    assert api(data={"body": REPLY}).status_code == 201


def test_votes_and_sanctions_export_and_erasure(api, sessions, monkeypatch):
    post_id = api(data={"body": TEXT}).json()["id"]
    api(f"{NVDA}/{post_id}/helpful", {}, "account-b")
    api(f"{NVDA}/{post_id}/report", {"reason": "spam"}, "account-b")
    api(f"/api/discussion/posts/{post_id}/moderate", {"action": "suspend"}, "owner")
    monkeypatch.setattr(privacy.DocumentStore, "delete_tenant_prefix", lambda *args: 0)
    monkeypatch.setattr(privacy.RAGIndex, "delete_tenant_points", lambda *args: 0)
    monkeypatch.setattr(privacy.PrivacyService, "_delete_knowledge_vectors", staticmethod(lambda tid: 0))
    monkeypatch.setattr(privacy, "purge_llm_response_cache", lambda **kw: 0)
    with sessions() as db:
        tenant_a = db.scalar(sa.select(Tenant.id).where(Tenant.external_id == "account-a"))
        db.info.update(tenant_id=tenant_a, user_id="account-a")
        service = privacy.PrivacyService()
        exported = service.export_account(db)
        # La sanción es del sancionado y viaja en su export; el voto ajeno no.
        assert len(exported["company_forum_sanctions"]) == 1
        assert exported["company_post_votes"] == []
        service.delete_account(db, confirmation=privacy.DELETE_CONFIRMATION)
    with sessions() as db:
        assert db.scalar(sa.select(CompanyForumSanction.id)) is None
        # El voto de account-b cae con la publicación borrada (FK CASCADE).
        assert db.scalar(sa.select(CompanyPostVote.id)) is None


def test_migration_0183_additive_and_non_destructive(sessions):
    path = Path(__file__).parents[1] / "alembic/versions/0183_comunidad_hub.py"
    spec = importlib.util.spec_from_file_location("hub_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "0182_recommendation_snapshots"
    with sessions.begin() as db:
        conn = db.connection()
        migration.op = Operations(MigrationContext.configure(conn))
        migration.downgrade()
        migration.upgrade()
        migration.upgrade()
        for model in (CompanyPostVote, CompanyForumSanction):
            table = model.__table__
            assert set(table.c.keys()) == {c["name"] for c in sa.inspect(conn).get_columns(table.name)}
            assert {i.name for i in table.indexes} == {i["name"] for i in sa.inspect(conn).get_indexes(table.name)}
        actor = Tenant(external_id="account-hub")
        db.add(actor)
        db.flush()
        db.info.update(tenant_id=actor.id, user_id="account-hub")
        post = CompanyPost(company_id=1, user_id="account-hub",
                           author_username="norte", body=TEXT)
        db.add(post)
        db.flush()
        db.add(CompanyPostVote(post_id=post.id, user_id="account-hub"))
        db.flush()
        with pytest.raises(RuntimeError, match="votos o sanciones"):
            migration.downgrade()


def test_review_priority_reports_total_and_sanction_extension(api, sessions):
    # Tres comentarios reportados: oculto (3 reportes), visible con 2 y
    # visible con 1. La cola los ordena por esa prioridad, no por antigüedad.
    hidden_id = api(data={"body": TEXT}).json()["id"]
    two_id = api(data={"body": REPLY}, actor="account-b", alias="norte").json()["id"]
    one_id = api(MSFT, {"body": "¿Qué dato cambiaría tu opinión sobre MSFT?"},
                 actor="account-b", alias="norte").json()["id"]
    for actor in ("account-c", "account-d", "account-e"):
        api(f"{NVDA}/{hidden_id}/report", {"reason": "spam"}, actor=actor, alias=actor[-1] * 3)
    for actor in ("account-c", "account-d"):
        api(f"{NVDA}/{two_id}/report", {"reason": "abuso"}, actor=actor, alias=actor[-1] * 3)
    api(f"{MSFT}/{one_id}/report", {"reason": "otro"}, actor="account-c", alias="ccc")
    items = api(REVIEW, actor="owner").json()["items"]
    assert [item["id"] for item in items] == [hidden_id, two_id, one_id]
    assert [item["reports_total"] for item in items] == [3, 2, 1]
    assert all(item["created_at"] for item in items)
    # Suspender dos veces al mismo autor extiende una sola pausa vigente y
    # la cola la muestra en su otro comentario reportado.
    second_id = api(MSFT, {"body": TEXT}).json()["id"]
    api(f"{MSFT}/{second_id}/report", {"reason": "spam"}, actor="account-c", alias="ccc")
    first = api(f"/api/discussion/posts/{hidden_id}/moderate",
                {"action": "suspend"}, "owner").json()
    assert first["suspended_until"]
    assert api(data={"body": REPLY}).status_code == 423
    items = api(REVIEW, actor="owner").json()["items"]
    luz = [item for item in items if item["id"] == second_id]
    assert luz and luz[0]["suspended_until"] == first["suspended_until"]
    second = api(f"/api/discussion/posts/{second_id}/moderate",
                 {"action": "suspend"}, "owner").json()
    assert second["suspended_until"] >= first["suspended_until"]
    with sessions() as db:
        sanctions = db.scalars(sa.select(CompanyForumSanction)).all()
        assert len(sanctions) == 1


def test_follow_forum_author_from_post(api):
    post_id = api(data={"body": TEXT}).json()["id"]
    follow = f"{NVDA}/{post_id}/follow"
    # Seguirse a uno mismo no vale; otro miembro sí, y es idempotente.
    assert api(follow, {}).status_code == 422
    followed = api(follow, {}, actor="account-b", alias="norte")
    assert followed.status_code == 200
    assert followed.json() == {"followed": True, "author": "luz_3"}
    assert api(follow, {}, actor="account-b", alias="norte").json()["followed"] is True
    # El feed marca el autor como seguido solo para quien le sigue.
    mine = api(actor="account-b", alias="norte").json()["posts"][0]
    assert mine["followed"] is True and not mine["mine"]
    assert api().json()["posts"][0]["followed"] is False
    assert api(actor="account-c", alias=None).json()["posts"][0]["followed"] is False
    # Otra cotizada o un id inexistente: 404 al seguir, 200 al dejar de
    # seguir (sin oráculo y sin follow atascado).
    assert api(f"{MSFT}/{post_id}/follow", {}, actor="account-b", alias="norte").status_code == 404
    assert api(f"{NVDA}/999999/follow", {}, actor="account-b", alias="norte").status_code == 404
    assert api(f"{NVDA}/999999/follow", actor="account-b", method="DELETE").status_code == 200
    unfollowed = api(follow, actor="account-b", method="DELETE")
    assert unfollowed.json() == {"followed": False, "author": None}
    assert api(actor="account-b", alias="norte").json()["posts"][0]["followed"] is False


def test_demo_tenant_clean_post_and_votes_never_count_as_real(api, sessions):
    # El tenant es la marca canónica demo/E2E: alias y texto limpios no
    # convierten el seed en debate real en feed, hub ni conteos.
    real_id = api(data={"body": TEXT}).json()["id"]
    with sessions() as db:
        demo = Tenant(external_id="demo-community-limpia",
                      metadata_={"demo": True, "seed": "community-demo-v1"})
        db.add(demo)
        db.flush()
        company_id = db.scalar(sa.select(Company.id).where(Company.ticker == "NVDA"))
        post = CompanyPost(
            tenant_id=demo.id, user_id="demo-user-limpia", company_id=company_id,
            author_username="limpia", body="¿Qué margen esperáis este trimestre?",
            status="visible")
        db.add(post)
        db.flush()
        demo_post_id = post.id
        # Voto demo sobre el comentario real: tampoco suma útil ni puntos.
        db.add(CompanyPostVote(tenant_id=demo.id, user_id="demo-user-limpia",
                               post_id=real_id))
        db.commit()
    feed = api(actor="account-c", alias=None).json()
    assert [p["id"] for p in feed["posts"]] == [real_id]
    assert feed["posts"][0]["helpful"] == 0
    assert feed["posts"][0]["author_points"] == 0
    hub = api(HUB, actor="account-c", alias=None, params={"tickers": "NVDA"}).json()
    assert [p["id"] for p in hub["recent"]] == [real_id]
    assert hub["active"][0]["posts_30d"] == 1
    assert hub["active"][0]["authors_30d"] == 1
    assert hub["followed"][0]["posts_total"] == 1
    assert hub["leaders"] == []
    # Enlace directo y acciones sobre lo demo oculto: mismo 404.
    assert api(params={"reply_to": demo_post_id}, actor="account-c", alias=None).status_code == 404
    assert api(f"{NVDA}/{demo_post_id}/helpful", {}, actor="account-c").status_code == 404
    assert api(f"{NVDA}/{demo_post_id}/follow", {}, actor="account-c").status_code == 404
    assert api(f"{NVDA}/{demo_post_id}/report", {"reason": "spam"}, actor="account-c").status_code == 404
