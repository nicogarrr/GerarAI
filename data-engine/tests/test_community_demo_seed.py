"""Seed demo de Comunidad: oculto por defecto, idempotente y limpiable.

Con cero usuarios reales, la demo etiquetada era toda la comunidad
que veía una persona real. Sin opt-in (COMMUNITY_DEMO_VISIBLE=1) no
sale en feed, recientes ni descubrimiento y nunca cuenta como
actividad real; con opt-in se ve etiquetada tras lo real. El seed
sigue en la base de datos: limpiarlo es decisión de su dueño.
"""
import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.core.database  # noqa: F401 - registra listeners de tenant
from app.models import (
    CommunityProfile,
    Company,
    CompanyPost,
    SharedList,
    Tenant,
    ThesisInvestorFollow,
)
from app.models.community_thesis import (
    CommunityThesisComment,
    CommunityThesisLike,
    CommunityThesisPublication,
)
from app.services import community_profiles as profiles_service
from app.services import community_thesis_service as service
from app.services import company_forum as forum
from app.services import shared_lists as shared_lists_service
from app.services.activation_funnel import build_activation_funnel
from app.services.community_demo_seed import (
    cleanup_community_demo,
    seed_community_demo,
)
from app.services.thesis_comments import CommentError


def _session():
    eng = sa.create_engine(
        "sqlite://", poolclass=StaticPool,
        connect_args={"check_same_thread": False})
    app.core.database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    return eng, factory()


def _count(db, model) -> int:
    return db.scalar(
        select(func.count()).select_from(model)
        .execution_options(include_all_tenants=True)) or 0


def _companies(db, tickers):
    db.add_all(Company(ticker=t, name=t, exchange="NASDAQ",
                       company_type="operating",
                       valuation_model="standard_dcf") for t in tickers)
    db.commit()


def test_seed_demo_idempotente_oculto_y_fuera_de_conteos_publicos(monkeypatch):
    eng, db = _session()
    try:
        # Solo dos empresas en catálogo: su debate demo se siembra y el
        # resto se salta reportado, sin inventar empresas.
        _companies(db, ("MSFT", "NVDA"))
        first = seed_community_demo(db)
        second = seed_community_demo(db)
        assert first["publication_ids"] == second["publication_ids"]
        assert first["profiles"] == 4
        assert first["theses"] == 6
        assert first["comments"] == 8
        assert first["forum_posts"] == 4
        assert first["forum_posts_skipped"] == [
            "ASML", "SAN.MC", "IBE.MC", "BRK.B"]
        assert second["forum_posts"] == 4
        assert _count(db, CompanyPost) == 4
        posts = db.scalars(
            select(CompanyPost)
            .execution_options(include_all_tenants=True)).all()
        assert all(p.author_username.startswith("demo_") for p in posts)
        assert all(p.body.startswith("[DEMO]") for p in posts)
        assert all(p.status == "visible" for p in posts)
        assert _count(db, Tenant) == 4
        assert _count(db, CommunityProfile) == 4
        assert _count(db, CommunityThesisPublication) == 6
        assert _count(db, CommunityThesisComment) == 8
        assert _count(db, CommunityThesisLike) == 12
        assert _count(db, ThesisInvestorFollow) == 8

        profiles = db.scalars(
            select(CommunityProfile)
            .execution_options(include_all_tenants=True)).all()
        assert all(p.username.startswith("demo_") for p in profiles)
        assert all(p.bio.startswith("DEMO") for p in profiles)
        assert all(p.profile_public and not p.portfolio_public for p in profiles)

        publications = db.scalars(
            select(CommunityThesisPublication)
            .execution_options(include_all_tenants=True)).all()
        assert all(p.title.startswith("[DEMO]") for p in publications)
        assert all(p.summary.startswith("DEMO") for p in publications)
        assert all(p.visibility == "public" for p in publications)

        # Beta honesta: contadores reales a cero y, sin opt-in, una
        # persona real no ve la demo en ninguna lista de Comunidad.
        assert service.public_summary(db) == {
            "public_theses": 0,
            "authors": 0,
            "comments": 0,
            "public_profiles": 0,
        }
        db.info.update(tenant_id=999, user_id="lector", username="lector")
        feed = service.feed(db)
        assert feed["total"] == 0
        assert feed["items"] == []
        assert profiles_service.discover(db)["profiles"] == []
        hub = forum.hub(db, "MSFT,NVDA")
        assert hub["recent"] == []
        assert hub["followed_recent"] == []
        assert hub["active"] == []
        assert hub["followed"] == []
        assert hub["leaders"] == []
        assert forum.feed(db, "MSFT")["posts"] == []
        # El enlace directo tampoco es opt-in: perfil y detalle demo
        # responden el mismo 404 que lo inexistente. El seed sigue en
        # la base (conteos de arriba), no se borra en silencio.
        for direct in (
                lambda: profiles_service.get_profile(db, "demo_lucia"),
                lambda: service.detail(db, publications[0].id),
                lambda: service.list_comments(db, publications[0].id),
                lambda: profiles_service.follow(db, "demo_lucia")):
            try:
                direct()
            except Exception as exc:  # CommentError/CommunityThesisError
                assert getattr(exc, "status_code", getattr(exc, "status", None)) == 404
            else:
                raise AssertionError("contenido demo visible sin opt-in")

        # Opt-in claro de staging/demo: se ve etiquetada, sin contar.
        monkeypatch.setenv("COMMUNITY_DEMO_VISIBLE", "1")
        feed = service.feed(db)
        assert feed["total"] == 6
        assert {item["author"] for item in feed["items"]} == {
            "demo_lucia", "demo_marco", "demo_sofia", "demo_andres"}
        # Se ven etiquetadas, pero sus me gusta/comentarios sembrados no
        # cuentan como actividad real en ningún contador.
        assert all(item["comment_count"] == 0 for item in feed["items"])
        assert all(item["like_count"] == 0 for item in feed["items"])
        assert all(item["fork_count"] == 0 for item in feed["items"])
        assert all(item["author_profile_public"] for item in feed["items"])
        detail = service.detail(db, feed["items"][0]["id"])
        assert detail["like_count"] == 0
        assert detail["comment_count"] == 0
        # Un me gusta de una persona real sobre la demo sí cuenta: solo.
        liked = service.toggle_like(db, feed["items"][0]["id"])
        assert liked == {"liked": True, "like_count": 1}
        # Los follows sembrados entre perfiles demo no son seguidores.
        discover = profiles_service.discover(db)
        assert {p["username"] for p in discover["profiles"]} == {
            "demo_lucia", "demo_marco", "demo_sofia", "demo_andres"}
        assert all(p["followers"] == 0 for p in discover["profiles"])
        profile = profiles_service.get_profile(db, "demo_lucia")
        assert profile["followers"] == 0
        assert profile["following_count"] == 0
        # Los tenants demo no diluyen el embudo de activación.
        assert build_activation_funnel(db).tenants_total == 0

        # Debate con opt-in: visible en recientes (etiquetado en UI),
        # pero no cuenta en activos, seguidas ni referentes.
        hub = forum.hub(db, "MSFT,NVDA")
        assert len(hub["recent"]) == 4
        assert all(p["author"].startswith("demo_") for p in hub["recent"])
        assert all(p["body"].startswith("[DEMO]") for p in hub["recent"])
        assert len(hub["followed_recent"]) == 4
        assert hub["active"] == []
        assert hub["followed"] == []
        assert hub["leaders"] == []
    finally:
        db.close()
        eng.dispose()


def test_cleanup_demo_deja_la_comunidad_como_estaba():
    eng, db = _session()
    try:
        _companies(db, ("MSFT", "NVDA", "ASML", "SAN.MC", "IBE.MC", "BRK.B"))
        seeded = seed_community_demo(db)
        assert seeded["forum_posts"] == 8
        assert seeded["forum_posts_skipped"] == []
        report = cleanup_community_demo(db)
        assert report["tenants"] == 4
        assert report["theses"] == 6
        assert report["comments"] == 8
        assert report["forum_posts"] == 8
        for model in (
            Tenant, CommunityProfile, CommunityThesisPublication,
            CommunityThesisComment, CommunityThesisLike,
            ThesisInvestorFollow, CompanyPost,
        ):
            assert _count(db, model) == 0
        assert service.public_summary(db) == {
            "public_theses": 0,
            "authors": 0,
            "comments": 0,
            "public_profiles": 0,
        }
        # Limpiar dos veces también es inocuo.
        assert cleanup_community_demo(db)["theses"] == 0
    finally:
        db.close()
        eng.dispose()


def test_la_actividad_real_va_antes_que_la_demo_aunque_se_resiembre(monkeypatch):
    from app.models import KnowledgeDocument

    eng, db = _session()
    try:
        _companies(db, ("MSFT",))
        seed_community_demo(db)
        # Actividad real posterior al primer seed…
        real_tenant = Tenant(external_id="real-1", name="Real", status="active")
        db.add(real_tenant)
        db.flush()
        db.info.update(tenant_id=real_tenant.id, user_id="real-user",
                       username="inversora")
        db.add(CommunityProfile(
            tenant_id=real_tenant.id, user_id="real-user",
            username="inversora", bio="Real", profile_public=True))
        document = KnowledgeDocument(
            tenant_id=real_tenant.id, title="Tesis real", author="inversora",
            document_type="own_thesis", language="es", status="ready",
            checksum="real-1", ticker="MSFT", metadata_={})
        db.add(document)
        db.flush()
        db.add(CommunityThesisPublication(
            tenant_id=real_tenant.id, user_id="real-user",
            author_username="inversora", document_id=document.id,
            title="Tesis real", ticker="MSFT", summary="Real",
            visibility="public", version=1))
        company = db.scalar(select(Company).where(Company.ticker == "MSFT"))
        db.add(CompanyPost(
            tenant_id=real_tenant.id, user_id="real-user",
            company_id=company.id, author_username="inversora",
            body="Debate real", status="visible"))
        db.commit()
        # …y re-sembrar refresca la demo: no debe desplazar a la real.
        seed_community_demo(db)
        db.info.update(tenant_id=999, user_id="lector", username="lector")
        # Sin opt-in solo existe la actividad real, también en el total.
        feed = service.feed(db)
        assert feed["total"] == 1
        assert [item["author"] for item in feed["items"]] == ["inversora"]
        assert [p["username"] for p in
                profiles_service.discover(db)["profiles"]] == ["inversora"]
        hub = forum.hub(db, "MSFT")
        assert [p["author"] for p in hub["recent"]] == ["inversora"]
        # Con opt-in, la real sigue antes que la demo re-sembrada.
        monkeypatch.setenv("COMMUNITY_DEMO_VISIBLE", "1")
        feed = service.feed(db)
        assert feed["items"][0]["author"] == "inversora"
        assert {item["author"] for item in feed["items"][1:]} == {
            "demo_lucia", "demo_marco", "demo_sofia", "demo_andres"}
        discover = profiles_service.discover(db)
        assert discover["profiles"][0]["username"] == "inversora"
        hub = forum.hub(db, "MSFT")
        assert hub["recent"][0]["author"] == "inversora"
        assert hub["followed_recent"][0]["author"] == "inversora"
        assert hub["active"][0]["posts_30d"] == 1
        assert service.public_summary(db) == {
            "public_theses": 1, "authors": 1, "comments": 0,
            "public_profiles": 1,
        }
    finally:
        db.close()
        eng.dispose()


def test_listas_e2e_fuera_de_la_biblioteca_sin_opt_in(monkeypatch):
    """Regresión re-test: listas E2E en la biblioteca de Comunidad.

    Ni la de una cuenta de prueba (e2e_*) ni la titulada «E2E …» o
    «… de prueba» creada probando con una cuenta real salen a otra
    persona; tampoco la propia de prueba en biblioteca ni en «Tus
    listas» (no se borra: con opt-in vuelve), y copiar una oculta por
    id o por enlace es el mismo 404.
    """
    eng, db = _session()
    try:
        def lista(tenant_id, user_id, author, title):
            row = SharedList(
                tenant_id=tenant_id, user_id=user_id,
                author_username=author, kind="model", title=title,
                description="", visibility="community",
                items=[{"symbol": "MSFT", "weight_pct": 100.0}],
                token_hash=f"{tenant_id}-{user_id}-{title}".ljust(64, "x")[:64])
            db.add(row)
            db.flush()
            return row.id

        oculta_autor = lista(7, "e2e-user-1", "e2e_bot", "Cartera de prueba")
        oculta_titulo = lista(8, "real-2", "inversora", "E2E cartera")
        oculta_prueba = lista(8, "real-2", "inversora", "Lista de prueba")
        lista(8, "real-2", "inversora", "Cartera real")
        lista(999, "lector", "lector", "E2E mía")
        lista(999, "lector", "lector", "Mi cartera")
        db.commit()

        db.info.update(tenant_id=999, user_id="lector", username="lector")
        titles = {row["title"] for row in
                  shared_lists_service.community_library(db)["lists"]}
        assert titles == {"Cartera real", "Mi cartera"}
        mine = {row["title"] for row in
                shared_lists_service.mine(db)["lists"]}
        assert mine == {"Mi cartera"}
        for list_id in (oculta_autor, oculta_titulo, oculta_prueba):
            try:
                shared_lists_service.copy_community_list(db, list_id)
            except CommentError as exc:
                assert exc.status_code == 404
            else:
                raise AssertionError("lista E2E copiable por id")

        monkeypatch.setenv("COMMUNITY_DEMO_VISIBLE", "1")
        titles = {row["title"] for row in
                  shared_lists_service.community_library(db)["lists"]}
        assert titles == {"Cartera de prueba", "E2E cartera",
                          "Lista de prueba", "Cartera real",
                          "E2E mía", "Mi cartera"}
        mine = {row["title"] for row in
                shared_lists_service.mine(db)["lists"]}
        assert mine == {"E2E mía", "Mi cartera"}
    finally:
        db.close()
        eng.dispose()


def test_e2e_con_cuenta_real_oculto_en_detalle_comentarios_y_conteos(monkeypatch):
    """«E2E …» firmado por una cuenta real: el filtro por autor no lo
    caza, así que detalle, comentarios y conteos miran título/cuerpo."""
    from app.models import KnowledgeDocument, ThesisComment, ThesisVersion
    from app.services import thesis_comments as comments_service

    eng, db = _session()
    try:
        _companies(db, ("MSFT",))
        tenant = Tenant(external_id="real-9", name="Real", status="active")
        db.add(tenant)
        db.flush()
        document = KnowledgeDocument(
            tenant_id=tenant.id, title="Tesis real", author="inversora",
            document_type="own_thesis", language="es", status="ready",
            checksum="real-9", ticker="MSFT", metadata_={})
        document_prueba = KnowledgeDocument(
            tenant_id=tenant.id, title=" E2E flujo de comunidad",
            author="inversora", document_type="own_thesis", language="es",
            status="ready", checksum="real-9-e2e", ticker="MSFT",
            metadata_={})
        db.add_all([document, document_prueba])
        db.flush()
        real = CommunityThesisPublication(
            tenant_id=tenant.id, user_id="real-user",
            author_username="inversora", document_id=document.id,
            title="Tesis real", ticker="MSFT", summary="Real",
            visibility="public", version=1)
        prueba = CommunityThesisPublication(
            tenant_id=tenant.id, user_id="real-user",
            author_username="inversora", document_id=document_prueba.id,
            title=" E2E flujo de comunidad", ticker="MSFT", summary="Prueba",
            visibility="public", version=1)
        db.add_all([real, prueba])
        db.flush()
        db.add_all([
            CommunityThesisComment(
                tenant_id=tenant.id, user_id="real-user",
                author_username="inversora", publication_id=real.id,
                body="Comentario real", status="visible"),
            CommunityThesisComment(
                tenant_id=tenant.id, user_id="otro",
                author_username="e2e_bot", publication_id=real.id,
                body="Comentario de prueba", status="visible"),
            CommunityThesisComment(
                tenant_id=tenant.id, user_id="otro2",
                author_username="vecina", publication_id=real.id,
                body="E2E probando el flujo", status="visible"),
        ])
        company = db.scalar(select(Company).where(Company.ticker == "MSFT"))
        version = ThesisVersion(
            tenant_id=tenant.id, company_id=company.id, version=1,
            status="published", rating="mantener",
            thesis_markdown="# Tesis", executive_summary="Resumen")
        db.add(version)
        db.flush()
        db.add_all([
            ThesisComment(
                tenant_id=tenant.id, user_id="real-user",
                author_username="inversora", company_id=company.id,
                thesis_version_id=version.id, body="Opinion real",
                status="visible"),
            ThesisComment(
                tenant_id=tenant.id, user_id="e2e-user-1",
                author_username="e2e_bot", company_id=company.id,
                thesis_version_id=version.id, body="Opinion de prueba",
                status="visible"),
        ])
        db.commit()

        db.info.update(tenant_id=999, user_id="lector", username="lector")
        # Solo la tesis real cuenta y se lista; la E2E ni por enlace.
        assert service.public_summary(db) == {
            "public_theses": 1, "authors": 1, "comments": 1,
            "public_profiles": 0}
        assert [i["title"] for i in service.feed(db)["items"]] == ["Tesis real"]
        try:
            service.detail(db, prueba.id)
        except Exception as exc:
            assert getattr(exc, "status", None) == 404
        else:
            raise AssertionError("tesis E2E visible por enlace directo")
        comments = service.list_comments(db, real.id)
        assert comments["total"] == 1
        assert [c["body"] for c in comments["items"]] == ["Comentario real"]
        assert service.detail(db, real.id)["comment_count"] == 1
        db.info.update(tenant_id=tenant.id, user_id="lector",
                       username="lector")
        thesis_comments = comments_service.list_comments(db, "MSFT")
        db.info.update(tenant_id=999, user_id="lector", username="lector")
        assert [c["body"] for c in thesis_comments["comments"]] == [
            "Opinion real"]
        # La bandeja del autor no se llena de actividad de prueba.
        db.info.update(tenant_id=tenant.id, user_id="real-user",
                       username="inversora")
        assert service.notifications(db)["items"] == []
        # Con opt-in expreso vuelve todo, etiquetado por la UI.
        monkeypatch.setenv("COMMUNITY_DEMO_VISIBLE", "1")
        db.info.update(tenant_id=999, user_id="lector", username="lector")
        assert service.detail(db, prueba.id)["title"].strip().startswith("E2E")
        assert service.list_comments(db, real.id)["total"] == 3
    finally:
        db.close()
        eng.dispose()
