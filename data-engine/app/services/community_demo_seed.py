"""Seed demo de Comunidad, explícito, idempotente y limpiable.

Nicolás pidió ver Comunidad con varios usuarios antes de que exista
actividad real. Esto NO simula actividad real: cada perfil usa el
prefijo reservado ``demo_``, cada tesis empieza por ``[DEMO]``, la bio y
los comentarios dicen que son demostración, la UI pinta insignia Demo y
``public_summary`` excluye todo el prefijo de los conteos públicos.

También siembra debate de foro por empresa (``[DEMO]`` en cada
comentario): sin él, Comunidad enseñaba tesis demo arriba y «Todavía
no hay debate» abajo. El hub lo muestra etiquetado en recientes, pero
los conteos de actividad (activos, seguidas, referentes) excluyen el
prefijo demo: nunca cuenta como debate real. Si una empresa del seed
aún no existe en el catálogo, su comentario se salta y se reporta; no
se inventan empresas para la demo.

El seed vive en tenants propios (``demo-community-*``), sin cuentas de
acceso ni cartera pública. Repetirlo actualiza las mismas filas.
``cleanup_community_demo`` borra solo ese conjunto y las interacciones
sobre sus tesis, para dejar la comunidad como estaba.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.models import (
    CommunityProfile,
    Company,
    CompanyPost,
    CompanyPostReport,
    CompanyPostVote,
    KnowledgeChunk,
    KnowledgeDocument,
    Tenant,
    ThesisInvestorFollow,
    ThesisInvestorFollowEvent,
)
from app.models.community_thesis import (
    CommunityThesisAdoption,
    CommunityThesisComment,
    CommunityThesisCommentReport,
    CommunityThesisCorrection,
    CommunityThesisEntitlement,
    CommunityThesisLike,
    CommunityThesisPublication,
)

SEED_ID = "community-demo-v1"
DEMO_USERNAME_PREFIX = "demo_"
DEMO_TENANT_PREFIX = "demo-community-"

_USERS = (
    ("demo_lucia", "DEMO · Perfil de demostración para probar Comunidad. No es una persona real."),
    ("demo_marco", "DEMO · Perfil de demostración para probar Comunidad. No es una persona real."),
    ("demo_sofia", "DEMO · Perfil de demostración para probar Comunidad. No es una persona real."),
    ("demo_andres", "DEMO · Perfil de demostración para probar Comunidad. No es una persona real."),
)

# Sin cifras ni recomendaciones: el contenido enseña el formato de una
# tesis y qué habría que verificar con fuentes reales antes de decidir.
_THESES = (
    {
        "slug": "msft-calidad",
        "author": "demo_lucia",
        "ticker": "MSFT",
        "title": "[DEMO] Microsoft: cómo se vería una tesis de calidad",
        "summary": "DEMO · Ejemplo de tesis para probar el feed, la lectura y los comentarios. No es una recomendación.",
        "focus": "qué parte del negocio sostiene la recurrencia y qué dependencias habría que vigilar",
    },
    {
        "slug": "nvda-ciclo",
        "author": "demo_marco",
        "ticker": "NVDA",
        "title": "[DEMO] NVIDIA: preguntas antes de seguir el ciclo",
        "summary": "DEMO · Ejemplo para ver una tesis con debate sobre ciclo, clientes y capacidad. No es una recomendación.",
        "focus": "si la demanda es estructural o cíclica y qué señales lo distinguirían",
    },
    {
        "slug": "asml-foso",
        "author": "demo_sofia",
        "ticker": "ASML",
        "title": "[DEMO] ASML: foso, pedidos y cuellos de botella",
        "summary": "DEMO · Ejemplo de tesis industrial para probar perfiles, seguimiento y adopción. No es una recomendación.",
        "focus": "qué protege la posición competitiva y qué podría erosionarla",
    },
    {
        "slug": "san-banca",
        "author": "demo_andres",
        "ticker": "SAN.MC",
        "title": "[DEMO] Santander: qué mirar en una tesis bancaria",
        "summary": "DEMO · Ejemplo para comprobar cómo se lee una tesis de banca en Comunidad. No es una recomendación.",
        "focus": "calidad del balance, coste del riesgo y sostenibilidad del capital",
    },
    {
        "slug": "ibe-redes",
        "author": "demo_lucia",
        "ticker": "IBE.MC",
        "title": "[DEMO] Iberdrola: redes, renovables y regulación",
        "summary": "DEMO · Segundo ejemplo de la misma autora para ver el perfil con varias tesis. No es una recomendación.",
        "focus": "qué parte del crecimiento depende de regulación y qué parte de ejecución",
    },
    {
        "slug": "brk-disciplina",
        "author": "demo_andres",
        "ticker": "BRK.B",
        "title": "[DEMO] Berkshire: disciplina de capital como tesis",
        "summary": "DEMO · Ejemplo de tesis de conglomerado para probar búsqueda y detalle. No es una recomendación.",
        "focus": "cómo se asigna el capital y qué pasaría si cambia la dirección",
    },
)

_COMMENTS = (
    ("msft-calidad", "demo_marco", "[DEMO] Buen formato: separaría mejor qué es hecho, qué es supuesto y qué invalidaría la tesis."),
    ("msft-calidad", "demo_sofia", "[DEMO] Añadiría una sección de riesgos con la fuente que habría que revisar cada trimestre."),
    ("nvda-ciclo", "demo_lucia", "[DEMO] La pregunta clave para mí es qué señal veríamos primero si el ciclo gira."),
    ("nvda-ciclo", "demo_andres", "[DEMO] Falta el escenario bajista: qué tendría que pasar para que la tesis deje de valer."),
    ("asml-foso", "demo_marco", "[DEMO] Me gusta que el foso se explique sin cifras sueltas; ahora tocaría citar fuentes primarias."),
    ("san-banca", "demo_sofia", "[DEMO] En banca pediría siempre el puente entre beneficio, provisiones y capital."),
    ("ibe-redes", "demo_andres", "[DEMO] Separaría redes reguladas de renovables: se valoran con riesgos distintos."),
    ("brk-disciplina", "demo_lucia", "[DEMO] Buen ejemplo de tesis cualitativa; la parte difícil es ponerle precio sin inventar precisión."),
)

# Debate de foro demo: mismos autores y tickers que las tesis, sin
# cifras ni recomendaciones. Cada cuerpo empieza por [DEMO] y cabe en
# el límite del foro (280). Solo se siembra si la empresa ya existe en
# el catálogo; si no, se salta y se reporta en forum_posts_skipped.
_FORUM_POSTS = (
    ("MSFT", "demo_marco", "[DEMO] ¿Qué miraríais primero para saber si la recurrencia se mantiene: retención o precio?"),
    ("MSFT", "demo_sofia", "[DEMO] Yo empezaría por separar crecimiento de clientes nuevos y de clientes que ya pagan."),
    ("NVDA", "demo_lucia", "[DEMO] ¿Qué señal veríamos primero si el ciclo de demanda empieza a girar?"),
    ("NVDA", "demo_andres", "[DEMO] Antes de opinar pediría el escenario bajista: qué tendría que pasar para cambiar de idea."),
    ("ASML", "demo_marco", "[DEMO] El foso se entiende; lo difícil es ponerle precio sin inventar precisión. ¿Por dónde empezáis?"),
    ("SAN.MC", "demo_sofia", "[DEMO] En banca pediría siempre el puente entre beneficio, provisiones y capital antes de debatir."),
    ("IBE.MC", "demo_andres", "[DEMO] Separaría redes reguladas de renovables: se valoran con riesgos muy distintos."),
    ("BRK.B", "demo_lucia", "[DEMO] Buen ejemplo para debatir asignación de capital sin cifras sueltas: ¿qué hito lo confirmaría?"),
)

_FOLLOWS = (
    ("demo_lucia", "demo_marco"),
    ("demo_lucia", "demo_sofia"),
    ("demo_marco", "demo_sofia"),
    ("demo_marco", "demo_andres"),
    ("demo_sofia", "demo_andres"),
    ("demo_sofia", "demo_lucia"),
    ("demo_andres", "demo_lucia"),
    ("demo_andres", "demo_marco"),
)


def is_demo_username(username: str | None) -> bool:
    return bool(username and username.startswith(DEMO_USERNAME_PREFIX))


def _user_id(username: str) -> str:
    return f"demo-user-{username}"


def _tenant_external_id(username: str) -> str:
    return f"{DEMO_TENANT_PREFIX}{username}"


def _set_tenant(db: Session, tenant_id: int | None) -> None:
    if tenant_id is None:
        db.info.pop("tenant_id", None)
    else:
        db.info["tenant_id"] = tenant_id


def _chunks(thesis: dict) -> list[tuple[str, str]]:
    return [
        (
            "Qué probamos con esta demo",
            "DEMO · Esta tesis existe solo para comprobar cómo se ve Comunidad "
            f"con varios autores. El tema de ejemplo es {thesis['focus']}. "
            "No contiene una recomendación ni cifras de inversión.",
        ),
        (
            "Qué habría que verificar",
            "DEMO · Una tesis real debería citar fuentes primarias, separar "
            "hechos de supuestos, explicar cómo gana dinero la empresa, quién "
            "compite con ella y qué hitos confirmarían o invalidarían la idea.",
        ),
        (
            "Riesgos y preguntas",
            "DEMO · Antes de decidir habría que revisar valoración, balance, "
            "regulación, concentración de clientes y qué escenario bajista "
            "haría cambiar de opinión. Nada de esto sustituye ese trabajo.",
        ),
    ]


def _ensure_tenant(db: Session, username: str) -> Tenant:
    external_id = _tenant_external_id(username)
    tenant = db.scalar(select(Tenant).where(Tenant.external_id == external_id))
    if tenant is None:
        tenant = Tenant(
            external_id=external_id,
            name=f"DEMO Comunidad · {username}",
            status="active",
            metadata_={"demo": True, "seed": SEED_ID, "username": username},
        )
        db.add(tenant)
        db.flush()
        return tenant
    metadata = tenant.metadata_ or {}
    if metadata.get("seed") != SEED_ID or metadata.get("username") != username:
        raise RuntimeError(f"Tenant demo en conflicto: {external_id}")
    tenant.name = f"DEMO Comunidad · {username}"
    tenant.status = "active"
    tenant.metadata_ = {**metadata, "demo": True, "seed": SEED_ID, "username": username}
    db.flush()
    return tenant


def seed_community_demo(db: Session) -> dict:
    """Crea/actualiza el conjunto demo. Idempotente y transaccional."""
    previous_tenant = db.info.get("tenant_id")
    try:
        tenants: dict[str, Tenant] = {}
        for username, bio in _USERS:
            tenant = _ensure_tenant(db, username)
            tenants[username] = tenant
            _set_tenant(db, tenant.id)
            profile = db.scalar(
                select(CommunityProfile)
                .where(CommunityProfile.username == username)
                .execution_options(include_all_tenants=True)
            )
            if profile is None:
                profile = CommunityProfile(
                    tenant_id=tenant.id, user_id=_user_id(username),
                    username=username, bio=bio,
                    profile_public=True, portfolio_public=False,
                )
                db.add(profile)
            elif (profile.tenant_id, profile.user_id) != (tenant.id, _user_id(username)):
                raise RuntimeError(f"Username demo en conflicto: {username}")
            else:
                profile.bio = bio
                profile.profile_public = True
                profile.portfolio_public = False
            db.flush()

        publications: dict[str, CommunityThesisPublication] = {}
        now = datetime.now(UTC)
        for thesis in _THESES:
            author = thesis["author"]
            tenant = tenants[author]
            _set_tenant(db, tenant.id)
            checksum = hashlib.sha256(
                f"{SEED_ID}:{thesis['slug']}".encode()).hexdigest()
            document = db.scalar(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.checksum == checksum)
                .execution_options(include_all_tenants=True)
            )
            metadata = {
                "demo": True, "seed": SEED_ID, "slug": thesis["slug"],
                "visibility": "community", "public": True,
                "author_username": author,
            }
            if document is None:
                document = KnowledgeDocument(
                    tenant_id=tenant.id, title=thesis["title"], author=author,
                    document_type="own_thesis", language="es", status="ready",
                    checksum=checksum, ticker=thesis["ticker"],
                    metadata_=metadata,
                )
                db.add(document)
                db.flush()
            elif document.tenant_id != tenant.id:
                raise RuntimeError(f"Documento demo en conflicto: {thesis['slug']}")
            else:
                document.title = thesis["title"]
                document.author = author
                document.document_type = "own_thesis"
                document.language = "es"
                document.status = "ready"
                document.ticker = thesis["ticker"]
                document.metadata_ = metadata
                db.flush()

            wanted = _chunks(thesis)
            existing = {
                chunk.chunk_index: chunk
                for chunk in db.scalars(
                    select(KnowledgeChunk)
                    .where(KnowledgeChunk.knowledge_document_id == document.id)
                    .execution_options(include_all_tenants=True)
                ).all()
            }
            for index, (section, content) in enumerate(wanted):
                chunk = existing.pop(index, None)
                if chunk is None:
                    chunk = KnowledgeChunk(
                        tenant_id=tenant.id,
                        knowledge_document_id=document.id,
                        chunk_index=index, content=content,
                        section_title=section,
                        token_count=max(1, len(content.split())),
                        source_locator={"demo": True, "seed": SEED_ID},
                        metadata_={"demo": True, "seed": SEED_ID},
                    )
                    db.add(chunk)
                else:
                    chunk.content = content
                    chunk.section_title = section
                    chunk.token_count = max(1, len(content.split()))
                    chunk.source_locator = {"demo": True, "seed": SEED_ID}
                    chunk.metadata_ = {"demo": True, "seed": SEED_ID}
            for chunk in existing.values():
                db.delete(chunk)
            db.flush()

            publication = db.scalar(
                select(CommunityThesisPublication)
                .where(CommunityThesisPublication.document_id == document.id)
                .execution_options(include_all_tenants=True)
            )
            if publication is None:
                publication = CommunityThesisPublication(
                    tenant_id=tenant.id, user_id=_user_id(author),
                    author_username=author, document_id=document.id,
                    title=thesis["title"], ticker=thesis["ticker"],
                    summary=thesis["summary"], visibility="public",
                    version=1, published_at=now,
                )
                db.add(publication)
            elif (publication.tenant_id, publication.user_id) != (tenant.id, _user_id(author)):
                raise RuntimeError(f"Publicación demo en conflicto: {thesis['slug']}")
            else:
                publication.author_username = author
                publication.title = thesis["title"]
                publication.ticker = thesis["ticker"]
                publication.summary = thesis["summary"]
                publication.visibility = "public"
                publication.price_cents = None
                publication.published_at = publication.published_at or now
            db.flush()
            publications[thesis["slug"]] = publication

        for slug, author, body in _COMMENTS:
            tenant = tenants[author]
            _set_tenant(db, tenant.id)
            publication = publications[slug]
            comment = db.scalar(
                select(CommunityThesisComment)
                .where(
                    CommunityThesisComment.publication_id == publication.id,
                    CommunityThesisComment.tenant_id == tenant.id,
                    CommunityThesisComment.user_id == _user_id(author),
                    CommunityThesisComment.body == body,
                )
                .execution_options(include_all_tenants=True)
            )
            if comment is None:
                db.add(CommunityThesisComment(
                    tenant_id=tenant.id, user_id=_user_id(author),
                    author_username=author, publication_id=publication.id,
                    body=body, status="visible",
                ))
            else:
                comment.author_username = author
                comment.status = "visible"
            db.flush()

        # Me gusta cruzados: cada tesis recibe dos, nunca del autor.
        usernames = [username for username, _ in _USERS]
        like_count = 0
        for thesis in _THESES:
            publication = publications[thesis["slug"]]
            others = [name for name in usernames if name != thesis["author"]][:2]
            for author in others:
                tenant = tenants[author]
                _set_tenant(db, tenant.id)
                like = db.scalar(
                    select(CommunityThesisLike)
                    .where(
                        CommunityThesisLike.publication_id == publication.id,
                        CommunityThesisLike.tenant_id == tenant.id,
                        CommunityThesisLike.user_id == _user_id(author),
                    )
                    .execution_options(include_all_tenants=True)
                )
                if like is None:
                    db.add(CommunityThesisLike(
                        tenant_id=tenant.id, user_id=_user_id(author),
                        author_username=author, publication_id=publication.id,
                    ))
                else:
                    like.author_username = author
                like_count += 1
                db.flush()

        # Debate de foro demo, idempotente por (empresa, autor, cuerpo).
        # Sin empresa en catálogo no se inventa: se salta y se reporta.
        forum_posts = 0
        forum_posts_skipped: list[str] = []
        for ticker, author, body in _FORUM_POSTS:
            tenant = tenants[author]
            _set_tenant(db, tenant.id)
            company = db.scalar(
                select(Company).where(Company.ticker == ticker))
            if company is None:
                forum_posts_skipped.append(ticker)
                continue
            post = db.scalar(
                select(CompanyPost)
                .where(
                    CompanyPost.company_id == company.id,
                    CompanyPost.tenant_id == tenant.id,
                    CompanyPost.user_id == _user_id(author),
                    CompanyPost.body == body,
                )
                .execution_options(include_all_tenants=True)
            )
            if post is None:
                db.add(CompanyPost(
                    tenant_id=tenant.id, user_id=_user_id(author),
                    company_id=company.id, author_username=author,
                    body=body, status="visible",
                ))
            else:
                post.author_username = author
                post.status = "visible"
            forum_posts += 1
            db.flush()

        for follower, followed in _FOLLOWS:
            tenant = tenants[follower]
            _set_tenant(db, tenant.id)
            follow = db.scalar(
                select(ThesisInvestorFollow)
                .where(
                    ThesisInvestorFollow.tenant_id == tenant.id,
                    ThesisInvestorFollow.user_id == _user_id(follower),
                    ThesisInvestorFollow.followed_tenant_id == tenants[followed].id,
                    ThesisInvestorFollow.followed_user_id == _user_id(followed),
                )
                .execution_options(include_all_tenants=True)
            )
            if follow is None:
                db.add(ThesisInvestorFollow(
                    tenant_id=tenant.id, user_id=_user_id(follower),
                    followed_tenant_id=tenants[followed].id,
                    followed_user_id=_user_id(followed),
                ))
                db.flush()

        db.commit()
        return {
            "seed": SEED_ID,
            "users": usernames,
            "profiles": len(_USERS),
            "theses": len(_THESES),
            "comments": len(_COMMENTS),
            "likes": like_count,
            "forum_posts": forum_posts,
            "forum_posts_skipped": forum_posts_skipped,
            "follows": len(_FOLLOWS),
            "publication_ids": {
                slug: publication.id for slug, publication in publications.items()
            },
        }
    except Exception:
        db.rollback()
        raise
    finally:
        _set_tenant(db, previous_tenant)


def cleanup_community_demo(db: Session) -> dict:
    """Borra solo el seed demo y las interacciones sobre sus tesis."""
    previous_tenant = db.info.get("tenant_id")
    _set_tenant(db, None)
    try:
        tenants = list(db.scalars(
            select(Tenant).where(Tenant.external_id.like(f"{DEMO_TENANT_PREFIX}%"))
        ).all())
        demo_tenants = [
            tenant for tenant in tenants
            if (tenant.metadata_ or {}).get("seed") == SEED_ID
        ]
        tenant_ids = [tenant.id for tenant in demo_tenants]
        publications = list(db.scalars(
            select(CommunityThesisPublication)
            .where(or_(
                CommunityThesisPublication.tenant_id.in_(tenant_ids or [-1]),
                CommunityThesisPublication.author_username.like(
                    "demo\\_%", escape="\\"),
            ))
            .execution_options(include_all_tenants=True)
        ).all())
        publication_ids = [publication.id for publication in publications]
        document_ids = [publication.document_id for publication in publications]

        adoptions = list(db.scalars(
            select(CommunityThesisAdoption)
            .where(CommunityThesisAdoption.publication_id.in_(
                publication_ids or [-1]))
            .execution_options(include_all_tenants=True)
        ).all())
        copied_document_ids = [
            adoption.copied_document_id for adoption in adoptions
            if adoption.copied_document_id is not None
        ]
        comment_ids = list(db.scalars(
            select(CommunityThesisComment.id)
            .where(or_(
                CommunityThesisComment.publication_id.in_(publication_ids or [-1]),
                CommunityThesisComment.tenant_id.in_(tenant_ids or [-1]),
                CommunityThesisComment.author_username.like(
                    "demo\\_%", escape="\\"),
            ))
            .execution_options(include_all_tenants=True)
        ).all())

        forum_post_ids = list(db.scalars(
            select(CompanyPost.id)
            .where(or_(
                CompanyPost.tenant_id.in_(tenant_ids or [-1]),
                CompanyPost.author_username.like("demo\\_%", escape="\\"),
            ))
            .execution_options(include_all_tenants=True)
        ).all())

        def wipe(statement) -> None:
            db.execute(statement.execution_options(include_all_tenants=True))

        wipe(delete(CommunityThesisCommentReport).where(or_(
            CommunityThesisCommentReport.comment_id.in_(comment_ids or [-1]),
            CommunityThesisCommentReport.tenant_id.in_(tenant_ids or [-1]),
        )))
        wipe(delete(CommunityThesisCorrection).where(
            CommunityThesisCorrection.publication_id.in_(publication_ids or [-1])))
        wipe(delete(CommunityThesisEntitlement).where(
            CommunityThesisEntitlement.publication_id.in_(publication_ids or [-1])))
        wipe(delete(CommunityThesisAdoption).where(
            CommunityThesisAdoption.publication_id.in_(publication_ids or [-1])))
        wipe(delete(CommunityThesisLike).where(or_(
            CommunityThesisLike.publication_id.in_(publication_ids or [-1]),
            CommunityThesisLike.tenant_id.in_(tenant_ids or [-1]),
        )))
        wipe(delete(CommunityThesisComment).where(
            CommunityThesisComment.id.in_(comment_ids or [-1])))
        # Una copia real de una tesis demo deja de apuntar a un origen
        # borrado; la copia del usuario no se toca.
        wipe(update(CommunityThesisPublication)
             .where(CommunityThesisPublication.forked_from_publication_id.in_(
                 publication_ids or [-1]))
             .values(forked_from_publication_id=None, forked_from_author=None))
        wipe(delete(CommunityThesisPublication).where(
            CommunityThesisPublication.id.in_(publication_ids or [-1])))

        all_document_ids = sorted(set(document_ids + copied_document_ids))
        wipe(delete(KnowledgeChunk).where(
            KnowledgeChunk.knowledge_document_id.in_(all_document_ids or [-1])))
        wipe(delete(KnowledgeDocument).where(
            KnowledgeDocument.id.in_(all_document_ids or [-1])))
        # Debate demo: votos y reportes sobre él fuera con el post. Las
        # respuestas reales a un post demo no se borran: su reply_to_id
        # queda a NULL por la FK y siguen siendo de su autor.
        wipe(delete(CompanyPostVote).where(
            CompanyPostVote.post_id.in_(forum_post_ids or [-1])))
        wipe(delete(CompanyPostReport).where(
            CompanyPostReport.post_id.in_(forum_post_ids or [-1])))
        wipe(delete(CompanyPost).where(
            CompanyPost.id.in_(forum_post_ids or [-1])))
        wipe(delete(ThesisInvestorFollow).where(or_(
            ThesisInvestorFollow.tenant_id.in_(tenant_ids or [-1]),
            ThesisInvestorFollow.followed_tenant_id.in_(tenant_ids or [-1]),
        )))
        wipe(delete(ThesisInvestorFollowEvent).where(
            ThesisInvestorFollowEvent.tenant_id.in_(tenant_ids or [-1])))
        wipe(delete(CommunityProfile).where(or_(
            CommunityProfile.tenant_id.in_(tenant_ids or [-1]),
            CommunityProfile.username.like("demo\\_%", escape="\\"),
        )))
        wipe(delete(Tenant).where(Tenant.id.in_(tenant_ids or [-1])))
        db.commit()
        return {
            "seed": SEED_ID,
            "tenants": len(demo_tenants),
            "profiles": len(_USERS) if demo_tenants else 0,
            "theses": len(publications),
            "comments": len(comment_ids),
            "forum_posts": len(forum_post_ids),
            "documents": len(all_document_ids),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        _set_tenant(db, previous_tenant)
