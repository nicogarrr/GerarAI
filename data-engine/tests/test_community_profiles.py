"""Perfil inversor opt-in: cartera pública, seguir y copiar sin órdenes."""
import importlib.util
import json
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.community_profiles import router
from app.api.routes.shared_lists import router as lists_router
from app.core import auth, database
from app.models import (
    CashBalance,
    Company,
    KnowledgeDocument,
    Portfolio,
    Position,
    Tenant,
    ThesisInvestorFollow,
    ThesisVersion,
    WatchItem,
)
from app.models.community_thesis import CommunityThesisPublication
from app.services import privacy_service as privacy
from app.services import thesis_social
from tests.auth_helpers import auth_settings, bound_headers

SECRET = "community-profiles-test-secret"  # noqa: S105 - secreto de test, no real


@pytest.fixture
def sessions(monkeypatch):
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    with eng.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(privacy, "SessionLocal", factory)
    monkeypatch.setattr(privacy, "engine", eng)
    monkeypatch.setattr(auth, "get_settings",
                        lambda: auth_settings(strict=True, secret=SECRET))
    with factory() as db:
        nvda = Company(ticker="NVDA", name="NVIDIA", exchange="NASDAQ",
                       company_type="operating", valuation_model="standard_dcf")
        msft = Company(ticker="MSFT", name="Microsoft", exchange="NASDAQ",
                       company_type="operating", valuation_model="standard_dcf")
        db.add_all([nvda, msft])
        db.commit()
    yield factory
    eng.dispose()


@pytest.fixture
def api(sessions):
    app = FastAPI()
    app.include_router(router, prefix="/api/community")
    app.include_router(lists_router, prefix="/api/community")
    with TestClient(app) as client:
        def request(path, data=None, actor="account-a", *, alias="luz_3",
                    method=None):
            method = method or ("GET" if data is None else "POST")
            body = json.dumps(data).encode() if data is not None else b""
            headers = bound_headers(SECRET, actor, actor, method=method,
                                    path=path, body=body)
            if alias:
                headers["X-CavaAI-Username"] = alias
                headers["X-CavaAI-Username-Signature"] = auth.sign_username_identity(
                    SECRET, tenant_id=actor, user_id=actor,
                    timestamp=headers["X-CavaAI-Timestamp"],
                    nonce=headers["X-CavaAI-Nonce"], username=alias)
            if data is not None:
                headers["Content-Type"] = "application/json"
            return client.request(method, path, headers=headers, content=body)
        yield request


def _seed(api, sessions):
    """Cartera y tesis de account-a (luz_3); MSFT solo borrador."""
    api("/api/community/profile/me")
    with sessions() as db:
        tenant = db.scalar(sa.select(Tenant).where(Tenant.external_id == "account-a"))
        nvda = db.scalar(sa.select(Company).where(Company.ticker == "NVDA"))
        msft = db.scalar(sa.select(Company).where(Company.ticker == "MSFT"))
        portfolio = Portfolio(tenant_id=tenant.id, name="Main")
        db.add(portfolio)
        db.flush()
        db.add_all([
            Position(tenant_id=tenant.id, portfolio_id=portfolio.id,
                     company_id=nvda.id, quantity=Decimal("10"),
                     market_value_base=Decimal("7500")),
            Position(tenant_id=tenant.id, portfolio_id=portfolio.id,
                     company_id=msft.id, quantity=Decimal("5"),
                     market_value_base=Decimal("2500")),
            ThesisVersion(tenant_id=tenant.id, company_id=nvda.id, version=3,
                          status="published", thesis_markdown="t",
                          executive_summary="s", rating="buy"),
            ThesisVersion(tenant_id=tenant.id, company_id=msft.id, version=1,
                          status="draft", thesis_markdown="t",
                          executive_summary="s"),
        ])
        db.commit()
        return tenant.id


def _opt_in(api, *, profile=True, portfolio=True):
    return api("/api/community/profile/me",
               {"bio": "Calidad a largo plazo", "profile_public": profile,
                "portfolio_public": portfolio}, method="PUT")


def test_private_by_default_no_profile_no_portfolio(api, sessions):
    _seed(api, sessions)
    settings = api("/api/community/profile/me").json()
    assert settings == {"username": "luz_3", "bio": "", "profile_public": False,
                        "portfolio_public": False, "exists": False}
    # Sin opt-in: ni perfil, ni descubrimiento, ni copia. Mismo 404 que no existe.
    assert api("/api/community/profiles/luz_3", actor="account-b",
               alias="norte").status_code == 404
    assert api("/api/community/profiles/no_existe", actor="account-b",
               alias="norte").status_code == 404
    assert api("/api/community/profiles", actor="account-b",
               alias="norte").json() == {"profiles": []}
    assert api("/api/community/profiles/luz_3/copy-portfolio", {},
               actor="account-b", alias="norte").status_code == 404
    assert api("/api/community/profiles/luz_3/follow", {},
               actor="account-b", alias="norte").status_code == 404


def test_opt_in_profile_links_thesis_and_live_weights_only(api, sessions):
    _seed(api, sessions)
    # Cartera abierta pero perfil cerrado: sigue sin verse nada.
    assert _opt_in(api, profile=False, portfolio=True).status_code == 200
    assert api("/api/community/profiles/luz_3", actor="account-b",
               alias="norte").status_code == 404
    assert _opt_in(api).status_code == 200
    profile = api("/api/community/profiles/luz_3", actor="account-b", alias="norte")
    assert profile.status_code == 200, profile.text
    payload = profile.json()
    assert payload["username"] == "luz_3" and payload["mine"] is False
    assert payload["portfolio"]["items"] == [
        {"symbol": "NVDA", "company": "NVIDIA", "weight_pct": 75.0},
        {"symbol": "MSFT", "company": "Microsoft", "weight_pct": 25.0},
    ]
    assert "7500" not in profile.text and "quantity" not in profile.text
    # Solo tesis publicadas: el borrador de MSFT no sale.
    assert [(t["ticker"], t["version"]) for t in payload["theses"]] == [("NVDA", 3)]
    discover = api("/api/community/profiles", actor="account-b", alias="norte")
    assert [p["username"] for p in discover.json()["profiles"]] == ["luz_3"]
    assert discover.json()["profiles"][0]["portfolio_public"] is True


def test_profile_lists_uploaded_community_theses_not_private(api, sessions):
    """Autor → perfil → tesis: las subidas públicas/de pago salen con
    destino de lectura; la privada nunca, ni para el propio titular.
    Sin esto, un autor solo-subidas (o un perfil demo del seed) se
    veía «sin tesis» aunque el feed las enseñara."""
    tenant_id = _seed(api, sessions)
    with sessions() as db:
        for title, visibility, ticker in (
                ("[DEMO] MSFT", "public", "MSFT"),
                ("De pago", "paid", None),
                ("Privada", "private", "NVDA")):
            doc = KnowledgeDocument(
                tenant_id=tenant_id, title=title, document_type="own_thesis",
                ticker=ticker, language="es", status="ready", metadata_={})
            db.add(doc)
            db.flush()
            db.add(CommunityThesisPublication(
                tenant_id=tenant_id, user_id="account-a",
                author_username="luz_3", document_id=doc.id, title=title,
                ticker=ticker, visibility=visibility, version=1))
        db.commit()
    _opt_in(api)
    # La marcada [DEMO] solo la ve su titular en su perfil; para otro
    # lector queda fuera de la vista, igual que en el feed (#10551).
    for actor, alias, expected in (
            ("account-b", "norte", {"De pago"}),
            ("account-a", "luz_3", {"[DEMO] MSFT", "De pago"})):
        payload = api("/api/community/profiles/luz_3", actor=actor,
                      alias=alias).json()
        uploaded = {t["title"]: t for t in payload["theses"]
                    if t["publication_id"] is not None}
        assert set(uploaded) == expected
        if "[DEMO] MSFT" in uploaded:
            assert uploaded["[DEMO] MSFT"]["ticker"] == "MSFT"
            assert uploaded["[DEMO] MSFT"]["visibility"] == "public"
        assert uploaded["De pago"]["ticker"] is None
        assert uploaded["De pago"]["visibility"] == "paid"
        # La generada publicada sigue saliendo junto a las subidas.
        assert any(t["ticker"] == "NVDA" and t["publication_id"] is None
                   for t in payload["theses"])


def test_profile_without_portfolio_opt_in_hides_weights(api, sessions):
    _seed(api, sessions)
    _opt_in(api, profile=True, portfolio=False)
    payload = api("/api/community/profiles/luz_3", actor="account-b",
                  alias="norte").json()
    assert payload["portfolio"] is None and payload["portfolio_public"] is False
    assert api("/api/community/profiles/luz_3/copy-portfolio", {},
               actor="account-b", alias="norte").status_code == 404


def test_follow_unfollow_and_following_list(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    assert api("/api/community/profiles/luz_3/follow", {}).status_code == 422
    followed = api("/api/community/profiles/luz_3/follow", {},
                   actor="account-b", alias="norte")
    assert followed.json() == {"followed": True, "author": "luz_3"}
    again = api("/api/community/profiles/luz_3/follow", {},
                actor="account-b", alias="norte")
    assert again.json()["followed"] is True  # idempotente
    payload = api("/api/community/profiles/luz_3", actor="account-b",
                  alias="norte").json()
    assert payload["following"] is True and payload["followers"] == 1
    following = api("/api/community/profiles/following", actor="account-b",
                    alias="norte").json()
    assert [p["username"] for p in following["profiles"]] == ["luz_3"]
    unfollowed = api("/api/community/profiles/luz_3/follow", actor="account-b",
                     alias="norte", method="DELETE")
    assert unfollowed.json() == {"followed": False}
    assert api("/api/community/profiles/following", actor="account-b",
               alias="norte").json() == {"profiles": []}
    # Dejar de seguir lo inexistente: mismo 200, sin oráculo.
    assert api("/api/community/profiles/no_existe/follow", actor="account-b",
               alias="norte", method="DELETE").status_code == 200


def test_copy_portfolio_watchlist_weights_no_orders(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    copied = api("/api/community/profiles/luz_3/copy-portfolio", {},
                 actor="account-b", alias="norte")
    assert copied.status_code == 200, copied.text
    payload = copied.json()
    assert payload["added"] == 2 and payload["already"] == 0
    assert payload["orders_placed"] is False
    assert [i["weight_pct"] for i in payload["items"]] == [75.0, 25.0]
    again = api("/api/community/profiles/luz_3/copy-portfolio", {},
                actor="account-b", alias="norte").json()
    assert again["added"] == 0 and again["already"] == 2
    # Copiar no crea posiciones en la cartera de quien copia.
    with sessions() as db:
        tenant_b = db.scalar(sa.select(Tenant).where(Tenant.external_id == "account-b"))
        count = db.scalar(sa.select(sa.func.count(Position.id)).where(
            Position.tenant_id == tenant_b.id))
        assert count == 0


def test_closing_profile_hides_everything_immediately(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    api("/api/community/profiles/luz_3/follow", {}, actor="account-b", alias="norte")
    _opt_in(api, profile=False, portfolio=False)
    assert api("/api/community/profiles/luz_3", actor="account-b",
               alias="norte").status_code == 404
    assert api("/api/community/profiles/following", actor="account-b",
               alias="norte").json() == {"profiles": []}
    assert api("/api/community/profiles/luz_3/copy-portfolio", {},
               actor="account-b", alias="norte").status_code == 404


def test_settings_require_username_and_export_includes_profile(api, sessions):
    _seed(api, sessions)
    assert api("/api/community/profile/me", {"profile_public": True},
               alias=None, method="PUT").status_code == 403
    _opt_in(api)
    with sessions() as db:
        tenant = db.scalar(sa.select(Tenant).where(Tenant.external_id == "account-a"))
        db.info["tenant_id"] = tenant.id
        data = privacy.PrivacyService().export_account(db)
    assert data["community_profiles"][0]["username"] == "luz_3"
    assert data["community_profiles"][0]["portfolio_public"] is True


def test_migration_0191_additive_and_non_destructive():
    path = (Path(__file__).resolve().parents[1] / "alembic" / "versions"
            / "0191_perfil_inversor.py")
    spec = importlib.util.spec_from_file_location("mig0191", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE tenants (id INTEGER PRIMARY KEY)")
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.upgrade()
            module.upgrade()  # idempotente sobre BD ya creada por init_db
            assert "community_profiles" in sa.inspect(conn).get_table_names()
            columns = {c["name"]: c for c in
                       sa.inspect(conn).get_columns("community_profiles")}
            assert {"profile_public", "portfolio_public"} <= set(columns)
            module.downgrade()
            assert "community_profiles" not in sa.inspect(conn).get_table_names()
    eng.dispose()


def test_unfollow_after_closing_profile_actually_unfollows(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    api("/api/community/profiles/luz_3/follow", {}, actor="account-b",
        alias="norte")
    _opt_in(api, profile=False, portfolio=False)
    # Con el perfil cerrado, dejar de seguir borra de verdad (antes
    # respondía 200 sin borrar y el follow resucitaba al reabrir).
    assert api("/api/community/profiles/luz_3/follow", actor="account-b",
               alias="norte", method="DELETE").json() == {"followed": False}
    _opt_in(api)
    payload = api("/api/community/profiles/luz_3", actor="account-b",
                  alias="norte").json()
    assert payload["following"] is False and payload["followers"] == 0
    with sessions() as db:
        assert db.scalar(sa.select(sa.func.count(ThesisInvestorFollow.id))) == 0


def test_closing_profile_closes_portfolio_and_bio_rejects_contact(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    closed = _opt_in(api, profile=False, portfolio=True).json()
    # Sin opt-in latente: cerrar el perfil apaga también la cartera.
    assert closed["profile_public"] is False
    assert closed["portfolio_public"] is False
    reopened = _opt_in(api, profile=True, portfolio=False).json()
    assert reopened["portfolio_public"] is False
    for bio in ("Escríbeme a luz@correo.com", "Mi canal https://ejemplo.com"):
        assert api("/api/community/profile/me",
                   {"bio": bio, "profile_public": True},
                   method="PUT").status_code == 422


def test_weights_gross_basis_shorts_and_unvalued_excluded(api, sessions):
    tenant_id = _seed(api, sessions)
    _opt_in(api)
    with sessions() as db:
        portfolio = db.scalar(sa.select(Portfolio))
        # Corto de MSFT en otra cartera del tenant: -2500 sobre bruto
        # 7500+2500+2500 -> NVDA 60 %, MSFT (2500-2500) neto 0: se excluye.
        msft = db.scalar(sa.select(Company).where(Company.ticker == "MSFT"))
        db.add(Position(tenant_id=tenant_id, portfolio_id=portfolio.id,
                        company_id=msft.id, quantity=Decimal("-5"),
                        market_value_base=Decimal("-2500")))
        # Valoración suspendida y nativo sin base: no entran en los pesos.
        nvda = db.scalar(sa.select(Company).where(Company.ticker == "NVDA"))
        db.add(Position(tenant_id=tenant_id, portfolio_id=portfolio.id,
                        company_id=nvda.id, quantity=Decimal("1"),
                        market_value_base=Decimal("999999"),
                        valuation_hold_reason="split sin precio verificado"))
        db.add(CashBalance(tenant_id=tenant_id, currency="EUR",
                           balance=Decimal("-4000")))  # deuda de margen
        db.commit()
    profile = api("/api/community/profiles/luz_3", actor="account-b",
                  alias="norte")
    items = profile.json()["portfolio"]["items"]
    # 7500 sobre bruto 12500: el corto compensa en el neto de MSFT (fuera
    # de la lista) pero sigue contando en el denominador bruto.
    assert items == [{"symbol": "NVDA", "company": "NVIDIA",
                      "weight_pct": 60.0}]
    assert "999999" not in profile.text and "4000" not in profile.text
    assert "bruta" in profile.json()["portfolio"]["note"]


def test_copy_does_not_duplicate_lowercase_watch_item(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    api("/api/community/profiles", actor="account-b", alias="norte")
    with sessions() as db:
        tenant_b = db.scalar(
            sa.select(Tenant).where(Tenant.external_id == "account-b"))
        db.add(WatchItem(tenant_id=tenant_b.id, symbol="nvda"))
        db.commit()
    copied = api("/api/community/profiles/luz_3/copy-portfolio", {},
                 actor="account-b", alias="norte").json()
    assert copied["added"] == 1 and copied["already"] == 1


def test_followed_investor_thesis_notifies_only_while_profile_open(api, sessions):
    tenant_id = _seed(api, sessions)
    _opt_in(api)
    api("/api/community/profiles/luz_3/follow", {}, actor="account-b",
        alias="norte")
    with sessions() as db:
        nvda = db.scalar(sa.select(Company).where(Company.ticker == "NVDA"))
        db.add(ThesisVersion(tenant_id=tenant_id, company_id=nvda.id,
                             version=4, status="published",
                             thesis_markdown="t", executive_summary="secreto",
                             rating="buy"))
        db.commit()
        tenant_b = db.scalar(
            sa.select(Tenant).where(Tenant.external_id == "account-b"))
        db.info["tenant_id"] = tenant_b.id
        db.info["user_id"] = "account-b"
        inbox = thesis_social.list_notifications(db)
    kinds = [n["kind"] for n in inbox["notifications"]]
    assert kinds == ["author_thesis"]
    # Solo empresa y versión: el resumen de la tesis no viaja en el aviso.
    assert "secreto" not in inbox["notifications"][0]["title"]
    assert inbox["notifications"][0]["body"] == ""


def test_freed_username_stops_resolving_to_previous_owner(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    # luz_3 cambia su nombre en Ajustes a luz_nueva sin guardar ajustes de
    # perfil: la fila quedaba congelada y el nombre liberado lo registra
    # otra cuenta. Su perfil no puede seguir resolviendo bajo luz_3.
    opened = api("/api/community/profile/me",
                 {"bio": "Soy la nueva luz_3", "profile_public": True,
                  "portfolio_public": False},
                 actor="account-b", alias="luz_3", method="PUT")
    assert opened.status_code == 200, opened.text
    profile = api("/api/community/profiles/luz_3", actor="account-c",
                  alias="mar").json()
    assert profile["bio"] == "Soy la nueva luz_3"
    assert profile["portfolio"] is None  # no es la cartera del anterior
    # Al volver firmando su nombre vigente, el perfil anterior se restaura
    # bajo luz_nueva con sus interruptores, sin tocar el de la nueva cuenta.
    mine = api("/api/community/profile/me", alias="luz_nueva").json()
    assert mine["username"] == "luz_nueva" and mine["profile_public"] is True
    assert mine["portfolio_public"] is True
    restored = api("/api/community/profiles/luz_nueva", actor="account-c",
                   alias="mar")
    assert restored.status_code == 200
    assert restored.json()["bio"] == "Calidad a largo plazo"


def test_username_change_syncs_profile_without_saving_settings(api, sessions):
    _seed(api, sessions)
    _opt_in(api)
    mine = api("/api/community/profile/me", alias="luz_nueva").json()
    assert mine["username"] == "luz_nueva"
    assert api("/api/community/profiles/luz_3", actor="account-b",
               alias="norte").status_code == 404
    assert api("/api/community/profiles/luz_nueva", actor="account-b",
               alias="norte").status_code == 200
    discover = api("/api/community/profiles", actor="account-b",
                   alias="norte").json()
    assert [p["username"] for p in discover["profiles"]] == ["luz_nueva"]


def test_reserved_username_cannot_open_profile(api, sessions):
    _seed(api, sessions)
    for alias in ("following", "admin", "gerarai"):
        assert api("/api/community/profile/me",
                   {"profile_public": True, "portfolio_public": True},
                   actor="account-b", alias=alias,
                   method="PUT").status_code == 422


def test_bio_rejects_bare_domains(api, sessions):
    _seed(api, sessions)
    for bio in ("Mi canal en ejemplo.com", "Escríbeme en t.me/canal",
                "Señales en mi-grupo.gg"):
        assert api("/api/community/profile/me",
                   {"bio": bio, "profile_public": True},
                   method="PUT").status_code == 422, bio
    ok = api("/api/community/profile/me",
             {"bio": "Calidad a largo plazo. Paciencia y PER bajo.",
              "profile_public": True}, method="PUT")
    assert ok.status_code == 200, ok.text


def test_rename_updates_live_author_aliases_without_rewriting_anonymous_comments(api, sessions):
    from app.models import CompanyPost, ThesisComment

    tenant_id = _seed(api, sessions)
    assert _opt_in(api).status_code == 200
    with sessions() as db:
        company = db.scalar(sa.select(Company).where(Company.ticker == "NVDA"))
        thesis = db.scalar(sa.select(ThesisVersion).where(ThesisVersion.company_id == company.id))
        db.add_all([
            CompanyPost(tenant_id=tenant_id, user_id="account-a", company_id=company.id,
                        author_username="luz_3", body="mine"),
            CompanyPost(tenant_id=tenant_id, user_id="different-user", company_id=company.id,
                        author_username="luz_3", body="theirs"),
            ThesisComment(tenant_id=tenant_id, user_id="account-a", company_id=company.id,
                          thesis_version_id=thesis.id, author_username=None, body="anonymous"),
        ])
        db.commit()
    assert api("/api/community/profile/me", alias="luz_nueva").status_code == 200
    with sessions() as db:
        posts = {p.body: p.author_username for p in db.scalars(sa.select(CompanyPost))}
        assert posts == {"mine": "luz_nueva", "theirs": "luz_3"}
        assert db.scalar(sa.select(ThesisComment)).author_username is None


def test_discover_and_following_batch_relationships(api, sessions):
    # Counts stay paired by full identity; a closed profile stays hidden.
    for actor, alias, public in [("a", "public_a", True), ("b", "public_b", True),
                                 ("c", "public_c", True), ("d", "closed_d", False)]:
        resp = api("/api/community/profile/me", {"profile_public": public},
                   actor=actor, alias=alias, method="PUT")
        assert resp.status_code == 200
    for actor, alias, target in [("a", "public_a", "public_b"), ("a", "public_a", "public_c"),
                                 ("c", "public_c", "public_b")]:
        assert api(f"/api/community/profiles/{target}/follow", {}, actor=actor, alias=alias).status_code == 200

    def relation_queries(fn):
        found = []
        with sessions() as db:
            tenant_id = db.scalar(sa.select(Tenant.id).where(Tenant.external_id == "a"))
            db.info.update(tenant_id=tenant_id, user_id="a", username="public_a")
            engine = db.get_bind()

            def watch(_conn, _cursor, statement, *_info):
                if "thesis_investor_follows" in statement.lower():
                    found.append(statement)

            sa.event.listen(engine, "before_cursor_execute", watch)
            try:
                return fn(db)["profiles"], found
            finally:
                sa.event.remove(engine, "before_cursor_execute", watch)

    from app.services import community_profiles

    discovered, relations = relation_queries(community_profiles.discover)
    assert {r["username"]: (r["followers"], r["following"]) for r in discovered} == {
        "public_a": (0, False), "public_b": (2, True), "public_c": (1, True),
    }
    assert len(relations) == 2
    followed, relations = relation_queries(community_profiles.following)
    assert [(r["username"], r["followers"], r["following"]) for r in followed] == [
        ("public_b", 2, True), ("public_c", 1, True),
    ]
    assert len(relations) == 2


def test_mixed_valuation_bases_do_not_publish_comparable_weights(api, sessions):
    tenant_id = _seed(api, sessions)
    _opt_in(api)
    with sessions() as db:
        portfolio = db.scalar(sa.select(Portfolio))
        stock = db.scalar(sa.select(Company).where(Company.ticker == "MSFT"))
        db.add(Position(tenant_id=tenant_id, portfolio_id=portfolio.id,
                        company_id=stock.id, quantity=Decimal("1"),
                        base_currency="JPY", market_value_base=Decimal("800000")))
        db.commit()
    profile = api("/api/community/profiles/luz_3", actor="account-b", alias="norte")
    assert profile.status_code == 200, profile.text
    portfolio = profile.json()["portfolio"]
    assert portfolio["items"] == []
    assert portfolio["weights_unavailable_reason"] == "mixed_valuation_bases"
    assert "800000" not in profile.text and "JPY" not in profile.text
    copy = api("/api/community/profiles/luz_3/copy-portfolio", {},
               actor="account-b", alias="norte")
    assert copy.status_code == 422
    model = api("/api/community/lists", {"kind": "model", "title": "Mi cartera"})
    assert model.status_code == 422
    assert "divisas base" in model.json()["detail"]


def test_copy_community_library_list_by_id_without_token(api, sessions):
    _seed(api, sessions)
    created = api("/api/community/lists", {
        "kind": "model", "title": "Cartera modelo", "visibility": "community"})
    assert created.status_code == 201, created.text
    list_id = created.json()["id"]
    # La biblioteca la muestra sin token; copiar por id añade sin duplicar.
    library = api("/api/community/lists/community", actor="account-b",
                  alias="norte").json()["lists"]
    assert [row["id"] for row in library] == [list_id]
    assert "token" not in library[0]
    copied = api(f"/api/community/lists/{list_id}/copy", {},
                 actor="account-b", alias="norte")
    assert copied.status_code == 200, copied.text
    assert copied.json() == {"added": 2, "already": 0, "title": "Cartera modelo"}
    again = api(f"/api/community/lists/{list_id}/copy", {},
                actor="account-b", alias="norte")
    assert again.json() == {"added": 0, "already": 2, "title": "Cartera modelo"}
    # Una lista de solo enlace no se copia por id: exige su token.
    linked = api("/api/community/lists", {
        "kind": "model", "title": "Solo enlace", "visibility": "link"})
    assert linked.status_code == 201, linked.text
    assert api(f"/api/community/lists/{linked.json()['id']}/copy", {},
               actor="account-b", alias="norte").status_code == 404
    # Revocada, tampoco; y un id inexistente da el mismo 404.
    assert api(f"/api/community/lists/{list_id}/revoke", {}).status_code == 200
    assert api(f"/api/community/lists/{list_id}/copy", {},
               actor="account-b", alias="norte").status_code == 404
    assert api("/api/community/lists/999999/copy", {},
               actor="account-b", alias="norte").status_code == 404


def test_released_alias_parks_without_disclosing_profile_id_or_listing_old_profile(api, sessions):
    from app.models import CommunityProfile

    _seed(api, sessions)
    assert _opt_in(api).status_code == 200
    opened = api("/api/community/profile/me", {"bio": "Cuenta nueva", "profile_public": True},
                 actor="account-b", alias="luz_3", method="PUT")
    assert opened.status_code == 200
    with sessions() as db:
        old = db.scalar(sa.select(CommunityProfile).where(CommunityProfile.user_id == "account-a"))
        assert old.username.startswith("~") and old.username != f"~{old.id}"
    discover = api("/api/community/profiles", actor="account-c", alias="norte").json()
    assert [profile["username"] for profile in discover["profiles"]] == ["luz_3"]
    restored = api("/api/community/profile/me", actor="account-a", alias="luz_nueva").json()
    assert restored["username"] == "luz_nueva" and restored["portfolio_public"] is True


def test_parked_alias_never_paints_as_author_in_community(api, sessions):
    """Al liberar luz_3 y reclamarlo otra cuenta, el contenido del autor
    anterior queda aparcado con «~token» en BD: ese valor interno no puede
    salir como autor en tesis, comentarios, foro, hub ni listas."""
    from app.models import CompanyPost
    from app.models.community_thesis import CommunityThesisComment
    from app.services import community_thesis_service, company_forum, shared_lists

    tenant_id = _seed(api, sessions)
    assert _opt_in(api).status_code == 200
    created = api("/api/community/lists", {
        "kind": "model", "title": "Cartera modelo", "visibility": "community"})
    assert created.status_code == 201, created.text
    with sessions() as db:
        company = db.scalar(sa.select(Company).where(Company.ticker == "NVDA"))
        doc = KnowledgeDocument(
            tenant_id=tenant_id, title="Tesis", document_type="own_thesis",
            ticker="NVDA", language="es", status="ready", metadata_={})
        db.add(doc)
        db.flush()
        pub = CommunityThesisPublication(
            tenant_id=tenant_id, user_id="account-a", author_username="luz_3",
            document_id=doc.id, title="Tesis", ticker="NVDA",
            visibility="public", version=1)
        db.add(pub)
        db.flush()
        db.add_all([
            CommunityThesisComment(
                tenant_id=tenant_id, user_id="account-a",
                author_username="luz_3", publication_id=pub.id, body="nota"),
            CompanyPost(tenant_id=tenant_id, user_id="account-a",
                        company_id=company.id, author_username="luz_3",
                        body="foro"),
        ])
        db.commit()
        pub_id = pub.id
    opened = api("/api/community/profile/me",
                 {"bio": "Cuenta nueva", "profile_public": True},
                 actor="account-b", alias="luz_3", method="PUT")
    assert opened.status_code == 200, opened.text
    assert api("/api/community/profiles", actor="account-c",
               alias="mar").status_code == 200
    with sessions() as db:
        parked = db.scalar(sa.select(
            CommunityThesisPublication.author_username).where(
                CommunityThesisPublication.id == pub_id))
        assert parked.startswith("~")
        tenant_c = db.scalar(sa.select(Tenant.id).where(
            Tenant.external_id == "account-c"))
        db.info.update(tenant_id=tenant_c, user_id="account-c", username="mar")
        feed = community_thesis_service.feed(db)
        comments = community_thesis_service.list_comments(db, pub_id)
        forum = company_forum.feed(db, "NVDA")
        hub = company_forum.hub(db)
        library = shared_lists.community_library(db)
    assert [item["author"] for item in feed["items"]] == [None]
    assert [item["author"] for item in comments["items"]] == [None]
    assert [post["author"] for post in forum["posts"]] == [""]
    assert [post["author"] for post in hub["recent"]] == [""]
    assert [row["author"] for row in library["lists"]] == [""]
    assert "~" not in repr((feed, comments, forum, hub, library))


def test_failed_alias_claim_does_not_commit_parking_of_previous_profile(api, sessions, monkeypatch):
    from app.services import community_profiles

    _seed(api, sessions)
    assert _opt_in(api).status_code == 200
    original = community_profiles._sync_author_username

    def fail_claim(db, tenant_id, user_id, username, **kwargs):
        if user_id == "account-b":
            raise sa.exc.IntegrityError("synthetic constraint", {}, RuntimeError("fixture"))
        return original(db, tenant_id, user_id, username, **kwargs)

    monkeypatch.setattr(community_profiles, "_sync_author_username", fail_claim)
    denied = api("/api/community/profile/me", {"bio": "No publicada", "profile_public": True},
                 actor="account-b", alias="luz_3", method="PUT")
    assert denied.status_code == 409
    existing = api("/api/community/profiles/luz_3", actor="account-c", alias="norte")
    assert existing.status_code == 200 and existing.json()["bio"] == "Calidad a largo plazo"


def test_public_portfolio_over_100_positions_declares_truncation(api, sessions):
    """Con >100 posiciones se muestran/copian las 100 mayores, declarado."""
    tenant_id = _seed(api, sessions)
    with sessions() as db:
        portfolio = db.scalar(sa.select(Portfolio).where(
            Portfolio.tenant_id == tenant_id))
        companies = [Company(ticker=f"T{i:03d}", name=f"Empresa {i}",
                             exchange="NASDAQ", company_type="operating",
                             valuation_model="standard_dcf")
                     for i in range(99)]
        db.add_all(companies)
        db.flush()
        # 2 del seed + 99 = 101 posiciones; valores decrecientes.
        db.add_all([
            Position(tenant_id=tenant_id, portfolio_id=portfolio.id,
                     company_id=company.id, quantity=Decimal("1"),
                     market_value_base=Decimal(1000 - i))
            for i, company in enumerate(companies)])
        db.commit()
    _opt_in(api)
    payload = api("/api/community/profiles/luz_3", actor="account-b",
                  alias="norte").json()
    assert len(payload["portfolio"]["items"]) == 100
    assert payload["portfolio"]["items_total"] == 101
    assert payload["portfolio"]["truncated"] is True
    copied = api("/api/community/profiles/luz_3/copy-portfolio", {},
                 actor="account-b", alias="norte").json()
    assert len(copied["items"]) == 100
    assert copied["items_total"] == 101
    assert copied["truncated"] is True and copied["omitted"] == 1
    assert copied["added"] + copied["already"] == 100


def test_demo_tenant_clean_profile_never_discovers_or_counts(api, sessions):
    # Tenant demo con username limpio: ni descubrir, ni enlace directo,
    # ni seguirle suma como persona real.
    from app.models import CommunityProfile

    api("/api/community/profile/me", actor="account-b", alias="norte")
    with sessions() as db:
        demo = Tenant(external_id="demo-community-limpia",
                      metadata_={"demo": True, "seed": "community-demo-v1"})
        db.add(demo)
        db.flush()
        db.add(CommunityProfile(
            tenant_id=demo.id, user_id="demo-user-limpia", username="limpia",
            bio="Perfil limpio", profile_public=True, portfolio_public=False))
        db.commit()
    discover = api("/api/community/profiles", actor="account-b", alias="norte")
    assert "limpia" not in [p["username"] for p in discover.json()["profiles"]]
    assert api("/api/community/profiles/limpia", actor="account-b",
               alias="norte").status_code == 404
    assert api("/api/community/profiles/limpia/follow", {},
               actor="account-b", alias="norte").status_code == 404
