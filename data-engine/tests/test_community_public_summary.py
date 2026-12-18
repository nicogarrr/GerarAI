"""Conteos públicos de la comunidad: solo cifras, sin contenido.

La página /comunidad-de-tesis se lee sin cuenta. «Pública» en una tesis
significa visible para miembros, no para internet: fuera de sesión solo
salen conteos agregados de lo que un miembro vería al entrar. Privadas,
de pago, comentarios retirados y perfiles cerrados no cuentan.
"""
import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.core.database  # noqa: F401 - registra listeners de tenant
from app.models import CommunityProfile, KnowledgeDocument, Tenant
from app.models.community_thesis import (
    CommunityThesisComment,
    CommunityThesisPublication,
)
from app.services import community_thesis_service as service


def _publication(session, *, tenant_id, author, visibility, title):
    doc = KnowledgeDocument(
        tenant_id=tenant_id, title=title, author=author,
        document_type="own_thesis", language="es", status="ready",
        metadata_={})
    session.add(doc)
    session.flush()
    pub = CommunityThesisPublication(
        tenant_id=tenant_id, user_id=f"user-{author}",
        author_username=author, document_id=doc.id, title=title,
        visibility=visibility, version=1)
    session.add(pub)
    session.flush()
    return pub


def test_public_summary_solo_cuenta_lo_visible_para_miembros():
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    app.core.database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with factory() as session:
        public = _publication(session, tenant_id=1, author="luz",
                              visibility="public", title="Pública")
        _publication(session, tenant_id=2, author="marco",
                     visibility="public", title="Otra pública")
        _publication(session, tenant_id=1, author="luz",
                     visibility="private", title="Privada")
        _publication(session, tenant_id=1, author="luz",
                     visibility="paid", title="De pago")
        session.add_all([
            CommunityThesisComment(
                tenant_id=2, user_id="user-marco", author_username="marco",
                publication_id=public.id, body="Visible", status="visible"),
            CommunityThesisComment(
                tenant_id=2, user_id="user-marco", author_username="marco",
                publication_id=public.id, body="Retirado", status="removed"),
            CommunityProfile(
                tenant_id=1, user_id="user-luz", username="luz",
                profile_public=True, portfolio_public=False),
            CommunityProfile(
                tenant_id=2, user_id="user-marco", username="marco",
                profile_public=False, portfolio_public=False),
        ])
        session.commit()

        # Sin identidad en la sesión: es la lectura de quien no tiene cuenta.
        assert service.public_summary(session) == {
            "public_theses": 2,
            "authors": 2,
            "comments": 1,
            "public_profiles": 1,
        }
    eng.dispose()


def test_public_summary_vacio_es_cero_real_no_inventado():
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    app.core.database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with factory() as session:
        assert service.public_summary(session) == {
            "public_theses": 0,
            "authors": 0,
            "comments": 0,
            "public_profiles": 0,
        }
    eng.dispose()


def test_public_summary_no_cuenta_perfiles_aparcados():
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    app.core.database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with factory() as session:
        session.add_all([
            CommunityProfile(
                tenant_id=1, user_id="user-luz", username="luz",
                profile_public=True, portfolio_public=False),
            # Nombre liberado y tomado por otra cuenta: la fila queda
            # aparcada con «~…», no resuelve y no debe contar como
            # perfil abierto en la puerta pública.
            CommunityProfile(
                tenant_id=2, user_id="user-marco", username="~aparcado123",
                profile_public=True, portfolio_public=True),
        ])
        session.commit()
        assert service.public_summary(session)["public_profiles"] == 1
    eng.dispose()


def test_public_summary_no_cuenta_tenant_demo_con_autor_y_titulo_limpios():
    # La marca canónica es el tenant: sin demo_/ [DEMO] en el texto, el
    # seed no puede inflar las cifras públicas.
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    app.core.database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    with factory() as session:
        demo = Tenant(external_id="demo-community-limpia",
                      metadata_={"demo": True, "seed": "community-demo-v1"})
        session.add(demo)
        session.flush()
        pub = _publication(session, tenant_id=demo.id, author="limpia",
                           visibility="public", title="Tesis limpia")
        session.add_all([
            CommunityThesisComment(
                tenant_id=demo.id, user_id="user-limpia",
                author_username="limpia", publication_id=pub.id,
                body="Comentario limpio", status="visible"),
            CommunityProfile(
                tenant_id=demo.id, user_id="user-limpia", username="limpia",
                profile_public=True, portfolio_public=False),
        ])
        session.commit()
        assert service.public_summary(session) == {
            "public_theses": 0, "authors": 0, "comments": 0,
            "public_profiles": 0,
        }
    eng.dispose()
