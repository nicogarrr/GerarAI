"""Seed demo de Comunidad: etiquetado, idempotente y limpiable.

La demo se ve dentro de Comunidad para probar el feed con varios
autores, pero nunca cuenta como actividad real en la puerta pública.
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
    Tenant,
    ThesisInvestorFollow,
)
from app.models.community_thesis import (
    CommunityThesisComment,
    CommunityThesisLike,
    CommunityThesisPublication,
)
from app.services import company_forum as forum
from app.services import community_thesis_service as service
from app.services.community_demo_seed import (
    cleanup_community_demo,
    seed_community_demo,
)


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


def test_seed_demo_idempotente_etiquetado_y_fuera_de_conteos_publicos():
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

        # Dentro se ve; fuera no cuenta como actividad real.
        assert service.public_summary(db) == {
            "public_theses": 0,
            "authors": 0,
            "comments": 0,
            "public_profiles": 0,
        }
        db.info.update(tenant_id=999, user_id="lector", username="lector")
        feed = service.feed(db)
        assert feed["total"] == 6
        assert {item["author"] for item in feed["items"]} == {
            "demo_lucia", "demo_marco", "demo_sofia", "demo_andres"}
        assert all(item["comment_count"] >= 1 for item in feed["items"])
        assert all(item["like_count"] == 2 for item in feed["items"])
        assert all(item["author_profile_public"] for item in feed["items"])

        # Debate: visible en recientes (etiquetado en UI), pero no
        # cuenta como actividad en activos, seguidas ni referentes.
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
