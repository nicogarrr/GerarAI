"""Social de tesis: colecciones, suscripciones/notificaciones, fork,
propuestas de mejora y likes. Comentarios/votos/seguir autores ya tenian
sus tests; aqui se prueba lo nuevo y su aislamiento entre tenants."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.models.entities import Base, Tenant, ThesisVersion
from app.services import thesis_comments as tc
from app.services import thesis_social as ts

_CO = ("INSERT INTO companies (ticker, name, exchange, currency, sector, industry, company_type,"
       " valuation_model, special_sources, special_risks, factor_tags, created_at, updated_at)"
       " VALUES ('{t}','{t}','NASDAQ','USD','Tech','Software','operating','standard_dcf',"
       "'[]','[]','[]','2026-11-09 00:00:00','2026-11-09 00:00:00')")


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with eng.connect() as conn:
        conn.execute(text(_CO.format(t="PLTR")))
        conn.execute(text(_CO.format(t="MSFT")))
        conn.commit()
    with Session(eng) as db:
        db.add_all([Tenant(external_id=f"t{i}", name=f"t{i}") for i in range(1, 5)])
        db.commit()
    yield eng
    eng.dispose()


def _s(engine, tenant, user="u", username="inversor_1"):
    db = Session(engine)
    db.info["tenant_id"], db.info["user_id"] = tenant, user
    if username is not None:
        db.info["username"] = username
    return db


def _publish(engine, tenant=1, company=1, version=1, status="published", summary="Resumen"):
    with Session(engine) as db:
        db.info["tenant_id"] = tenant
        row = ThesisVersion(company_id=company, version=version, status=status,
                            thesis_markdown="Texto de la tesis", executive_summary=summary)
        db.add(row)
        db.commit()
        return row.id


def test_collections_create_add_remove_and_public_listing(engine):
    _publish(engine)
    db = _s(engine, 2, username="ana")
    created = ts.create_collection(db, "Calidad", "Tesis solidas", "public")
    assert created["visibility"] == "public" and created["items"] == []
    added = ts.add_to_collection(db, "PLTR", created["id"])
    assert [item["ticker"] for item in added["items"]] == ["PLTR"]
    # Idempotente y visible como publica para otro tenant, sin datos del autor.
    ts.add_to_collection(db, "PLTR", created["id"])
    other = ts.list_collections(_s(engine, 3))
    assert other["collections"] == []
    assert other["public_collections"][0]["name"] == "Calidad"
    assert "tenant_id" not in str(other)
    removed = ts.remove_from_collection(db, "PLTR", created["id"])
    assert removed["items"] == []
    with pytest.raises(ts.SocialError) as exc:
        ts.create_collection(db, "Calidad")
    assert exc.value.status_code == 409
    # Otro tenant no puede borrar ni usar la coleccion ajena.
    with pytest.raises(ts.SocialError) as exc:
        ts.delete_collection(_s(engine, 3), created["id"])
    assert exc.value.status_code == 404
    assert ts.delete_collection(db, created["id"])["deleted"] is True


def test_subscription_notifies_only_new_published_versions(engine):
    _publish(engine, version=1)
    db = _s(engine, 2)
    assert ts.subscribe(db, "PLTR")["subscribed"] is True
    assert ts.list_notifications(db)["notifications"] == []
    # Un borrador nuevo no avisa; la siguiente publicada si, una sola vez.
    _publish(engine, version=2, status="draft")
    assert ts.list_notifications(db)["unread"] == 0
    _publish(engine, version=3, summary="Version nueva con mas evidencia")
    out = ts.list_notifications(db)
    assert out["unread"] == 1
    assert out["notifications"][0]["kind"] == "thesis_update"
    assert out["notifications"][0]["ticker"] == "PLTR"
    assert ts.list_notifications(db)["unread"] == 1  # dedup al releer
    assert ts.mark_notifications_read(db)["marked_read"] == 1
    assert ts.list_notifications(db)["unread"] == 0
    assert ts.unsubscribe(db, "PLTR")["subscribed"] is False


def test_followed_author_comment_notifies(engine):
    _publish(engine)
    # Autor titular comenta; el seguidor lo sigue y luego hay comentario nuevo
    # en otra empresa: la bandeja lo materializa.
    from app.models.entities import Portfolio, Position
    for tenant in (2, 3):
        db = _s(engine, tenant)
        pf = Portfolio(name="Main")
        db.add(pf)
        db.flush()
        db.add(Position(portfolio_id=pf.id, company_id=1, quantity=10))
        db.add(Position(portfolio_id=pf.id, company_id=2, quantity=10))
        db.commit()
        db.close()
    comment = tc.create_comment(_s(engine, 3, username="autor"),
                                "PLTR", "Tesis razonable con margen defendible.")
    follower = _s(engine, 2, username="seguidor")
    tc.follow_comment_author(follower, comment["id"])
    _publish(engine, company=2)
    tc.create_comment(_s(engine, 3, username="autor"),
                      "MSFT", "La recompra sostiene el beneficio por accion.")
    out = ts.list_notifications(follower)
    kinds = [n["kind"] for n in out["notifications"]]
    assert kinds == ["author_comment"]
    assert out["notifications"][0]["title"] == "autor comentó la tesis de MSFT"
    assert out["notifications"][0]["ticker"] == "MSFT"


def test_fork_creates_own_draft_with_provenance_and_is_idempotent(engine):
    source_id = _publish(engine, version=2)
    db = _s(engine, 2)
    out = ts.fork_thesis(db, "PLTR")
    assert out["forked"] is True and out["status"] == "draft" and out["source_version"] == 2
    again = ts.fork_thesis(db, "PLTR")
    assert again["already"] is True
    assert again["fork_thesis_version_id"] == out["fork_thesis_version_id"]
    with Session(engine) as check:
        check.info["tenant_id"] = 2
        draft = check.get(ThesisVersion, out["fork_thesis_version_id"])
        assert draft.status == "draft" and draft.tenant_id == 2
        assert "Copia de la tesis publicada v2" in draft.thesis_markdown
        assert draft.thesis_markdown.endswith("\n\nTexto de la tesis")
        assert draft.id != source_id
    state = ts.social_state(db, "PLTR")
    assert state["fork"]["source_version"] == 2
    assert state["history"][0]["forks"] == 1


def test_proposal_lifecycle_only_owner_decides_and_both_notified(engine):
    _publish(engine)
    proposer = _s(engine, 2, username="ana")
    proposal = ts.create_proposal(proposer, "PLTR", "Falta el riesgo de cliente",
                                  "La tesis no cuantifica la concentracion en el mayor cliente.")
    assert proposal["status"] == "pending" and proposal["mine"] is True
    with pytest.raises(ts.SocialError) as exc:
        ts.create_proposal(proposer, "PLTR", "Otra", "Segunda pendiente.")
    assert exc.value.status_code == 409
    # Un tercero ni la ve en el estado ni puede decidirla.
    third = ts.social_state(_s(engine, 3), "PLTR")
    assert third["proposals"] == []
    with pytest.raises(ts.SocialError) as exc:
        ts.decide_proposal(_s(engine, 3), proposal["id"], "accept")
    assert exc.value.status_code == 404
    owner = _s(engine, 1, username="dueno")
    inbox = ts.list_notifications(owner)
    assert [n["kind"] for n in inbox["notifications"]] == ["proposal_received"]
    decided = ts.decide_proposal(owner, proposal["id"], "accept", "Entra en la v2")
    assert decided["status"] == "accepted"
    out = ts.list_notifications(proposer)
    assert [n["kind"] for n in out["notifications"]] == ["proposal_decided"]
    with pytest.raises(ts.SocialError) as exc:
        ts.decide_proposal(owner, proposal["id"], "reject")
    assert exc.value.status_code == 409


def test_proposal_page_applies_reader_scope_before_its_limit(engine):
    from sqlalchemy import event

    version_id = _publish(engine)
    mine = ts.create_proposal(_s(engine, 2, "ana"), "PLTR", "Costes", "Analizar el margen.")
    # El mismo usuario en otro espacio y otros usuarios en el mío no son yo.
    for tenant, users in ((3, ["ana"]), (2, [f"otro-{i}" for i in range(50)])):
        with _s(engine, tenant) as db:
            db.add_all(ts.ThesisImprovementProposal(
                user_id=user, author_username=f"autor_{tenant}_{i}", company_id=1,
                thesis_version_id=version_id, target_tenant_id=1, title=user, body="Otra propuesta.",
            ) for i, user in enumerate(users))
            db.commit()

    with _s(engine, 2, "ana") as reader:
        hydrated = []

        @event.listens_for(reader, "loaded_as_persistent")
        def collect(_session, row):
            if isinstance(row, ts.ThesisImprovementProposal):
                hydrated.append(row.id)

        visible = ts.social_state(reader, "PLTR")["proposals"]
        assert [p["id"] for p in visible] == [mine["id"]]
        assert hydrated == [mine["id"]]
        assert visible[0]["mine"] and not visible[0]["can_decide"]
    assert ts.social_state(_s(engine, 4, "ana"), "PLTR")["proposals"] == []
    received = ts.social_state(_s(engine, 1, "dueño"), "PLTR")["proposals"]
    assert len(received) == 50 and all(p["can_decide"] for p in received)
    assert [p["title"] for p in received] == [f"otro-{i}" for i in reversed(range(50))]


def test_proposal_requires_username_and_rejects_personal_data(engine):
    _publish(engine)
    with pytest.raises(ts.SocialError) as exc:
        ts.create_proposal(_s(engine, 2, username=None), "PLTR", "Titulo", "Cuerpo valido.")
    assert exc.value.status_code == 403
    with pytest.raises(ts.SocialError) as exc:
        ts.create_proposal(_s(engine, 2), "PLTR", "Titulo", "Escribeme a ana@example.com")
    assert exc.value.status_code == 422


def test_comment_like_toggle_and_no_self_like(engine):
    _publish(engine)
    from app.models.entities import Portfolio, Position
    for tenant in (2, 3):
        db = _s(engine, tenant)
        pf = Portfolio(name="Main")
        db.add(pf)
        db.flush()
        db.add(Position(portfolio_id=pf.id, company_id=1, quantity=10))
        db.commit()
        db.close()
    comment = tc.create_comment(_s(engine, 3, username="autor"),
                                "PLTR", "Tesis razonable con margen defendible.")
    liker = _s(engine, 2, username="ana")
    assert ts.toggle_comment_like(liker, comment["id"]) == {
        "comment_id": comment["id"], "liked": True, "like_count": 1}
    listed = tc.list_comments(liker, "PLTR")
    assert listed["comments"][0]["like_count"] == 1
    assert listed["comments"][0]["my_like"] is True
    assert ts.toggle_comment_like(liker, comment["id"])["liked"] is False
    with pytest.raises(ts.SocialError) as exc:
        ts.toggle_comment_like(_s(engine, 3, username="autor"), comment["id"])
    assert exc.value.status_code == 422


def test_social_state_history_counts_per_version(engine):
    _publish(engine, version=1)
    _publish(engine, version=2)
    state = ts.social_state(_s(engine, 2), "PLTR")
    assert state["version"] == 2 and state["subscribed"] is False
    assert [row["version"] for row in state["history"]] == [2, 1]
    assert state["history"][0]["current"] is True
    assert state["history"][1]["current"] is False


def test_unsubscribe_and_remove_collection_after_unpublish(engine):
    thesis_id = _publish(engine)
    db = _s(engine, 2, username="ana")
    ts.subscribe(db, "PLTR")
    collection = ts.create_collection(db, "Seguimiento")
    ts.add_to_collection(db, "PLTR", collection["id"])
    # El autor retira la tesis: deshacer no puede quedar atascado en 404.
    with Session(engine) as owner:
        owner.info["tenant_id"] = 1
        owner.get(ThesisVersion, thesis_id).status = "draft"
        owner.commit()
    assert ts.unsubscribe(db, "PLTR")["subscribed"] is False
    assert ts.remove_from_collection(db, "PLTR", collection["id"])["items"] == []
    with pytest.raises(ts.SocialError) as exc:
        ts.unsubscribe(db, "NOPE")
    assert exc.value.status_code == 404


def test_notification_body_scrubbed_when_comment_hidden(engine):
    _publish(engine)
    from app.models.entities import Portfolio, Position, ThesisComment
    for tenant in (2, 3):
        db = _s(engine, tenant)
        pf = Portfolio(name="Main")
        db.add(pf)
        db.flush()
        db.add(Position(portfolio_id=pf.id, company_id=1, quantity=10))
        db.add(Position(portfolio_id=pf.id, company_id=2, quantity=10))
        db.commit()
        db.close()
    comment = tc.create_comment(_s(engine, 3, username="autor"),
                                "PLTR", "Tesis razonable con margen defendible.")
    follower = _s(engine, 2, username="seguidor")
    tc.follow_comment_author(follower, comment["id"])
    _publish(engine, company=2)
    second = tc.create_comment(_s(engine, 3, username="autor"),
                               "MSFT", "La recompra sostiene el beneficio.")
    out = ts.list_notifications(follower)
    assert out["notifications"][0]["body"] == "La recompra sostiene el beneficio."
    # Moderado despues: la bandeja deja de ensenar el texto copiado.
    with Session(engine) as mod:
        mod.info["tenant_id"] = 3
        mod.get(ThesisComment, second["id"]).status = "hidden"
        mod.commit()
    out = ts.list_notifications(follower)
    assert out["notifications"][0]["body"] == ""
    assert "recompra" not in out["notifications"][0]["title"]


def test_following_and_unfollow_author_without_profile(engine):
    _publish(engine)
    from app.models.entities import Portfolio, Position
    from app.services import community_profiles as cp
    for tenant in (2, 3):
        db = _s(engine, tenant)
        pf = Portfolio(name="Main")
        db.add(pf)
        db.flush()
        db.add(Position(portfolio_id=pf.id, company_id=1, quantity=10))
        db.commit()
        db.close()
    comment = tc.create_comment(_s(engine, 3, username="autor"),
                                "PLTR", "Tesis razonable con margen defendible.")
    follower = _s(engine, 2, username="seguidor")
    tc.follow_comment_author(follower, comment["id"])
    # Sin fila de perfil el follow se lista y se puede deshacer por nombre.
    listed = cp.following(follower)["profiles"]
    assert [p["username"] for p in listed] == ["autor"]
    assert listed[0]["following"] is True
    assert cp.unfollow(follower, "autor") == {"followed": False}
    assert cp.following(follower)["profiles"] == []
    # Idempotente y sin oraculo para nombres inexistentes.
    assert cp.unfollow(follower, "autor") == {"followed": False}
    assert cp.unfollow(follower, "nadie_asi") == {"followed": False}


def test_forum_reply_and_followed_author_post_notify(engine):
    from app.models.entities import CompanyPost
    from app.services import company_forum as forum

    mine = forum.publish(_s(engine, 2, username="ana"), "PLTR",
                         "El margen aguanta si crece el segmento comercial.", None)
    reply = forum.publish(_s(engine, 3, username="marco"), "PLTR",
                          "De acuerdo, pero vigila la concentracion de clientes.",
                          reply_to=mine["id"])
    out = ts.list_notifications(_s(engine, 2, username="ana"))
    assert [n["kind"] for n in out["notifications"]] == ["forum_reply"]
    assert out["notifications"][0]["ticker"] == "PLTR"
    assert "@marco" in out["notifications"][0]["title"]
    # Mi propia respuesta no me avisa y releer no duplica.
    forum.publish(_s(engine, 2, username="ana"), "PLTR",
                  "Gracias, lo reviso en el proximo trimestral.",
                  reply_to=mine["id"])
    assert ts.list_notifications(_s(engine, 2, username="ana"))["unread"] == 1
    # Si la respuesta se retira, la bandeja deja de ensenar su texto.
    with Session(engine) as mod:
        mod.info["tenant_id"] = 3
        row = mod.get(CompanyPost, reply["id"])
        row.status, row.body = "removed", ""
        mod.commit()
    out = ts.list_notifications(_s(engine, 2, username="ana"))
    assert out["notifications"][0]["body"] == ""
    assert "marco" not in out["notifications"][0]["title"]


def test_subscription_tracks_baseline_lineage_without_copying_summary(engine):
    from app.models.entities import ThesisSocialNotification

    _publish(engine, tenant=1, version=1)
    db = _s(engine, 2)
    ts.subscribe(db, "PLTR")
    _publish(engine, tenant=3, version=25, summary="Unrelated thesis summary")
    assert ts.list_notifications(db)["notifications"] == []
    expected = _publish(engine, tenant=1, version=2, summary="Full thesis text")
    out = ts.list_notifications(db)["notifications"]
    assert [(item["thesis_version_id"], item["body"]) for item in out] == [(expected, "")]
    assert db.query(ThesisSocialNotification).one().body == ""


def test_legacy_thesis_update_without_version_does_not_keep_text(engine):
    from app.models.entities import ThesisSocialNotification

    db = _s(engine, 2)
    row = ThesisSocialNotification(user_id="u", kind="thesis_update", dedup_key="old-thesis",
                                  title="Aviso anterior", body="Texto de tesis anterior")
    db.add(row)
    db.commit()
    out = ts.list_notifications(db)["notifications"]
    assert len(out) == 1
    assert out[0]["body"] == ""
    assert row.body == ""


@pytest.mark.parametrize(
    ("alias", "linked", "visible"),
    [("ana_123", True, True), ("ana", True, False), ("ana_123", False, False)],
)
def test_author_notice_requires_exact_alias_and_published_version(engine, alias, linked, visible):
    from app.models.entities import CommunityProfile, ThesisSocialNotification

    version_id = _publish(engine)
    with _s(engine, 1, user="autor", username=alias) as owner:
        owner.add(CommunityProfile(user_id="autor", username=alias, profile_public=True))
        owner.commit()
    db = _s(engine, 2)
    # Aviso anterior al cambio de alias o a la retirada de la versión
    # (la FK de la notificación usa ON DELETE SET NULL).
    title = "@ana_123 publico la tesis de PLTR (v1)"
    notice = ThesisSocialNotification(
        user_id="u", kind="author_thesis", dedup_key=f"author_thesis:{version_id}",
        company_id=1, thesis_version_id=version_id if linked else None, title=title,
        body="Resumen antiguo que no debe salir",
    )
    db.add(notice)
    db.commit()

    items = ts.list_notifications(db)["notifications"]
    assert len(items) == 1
    assert ("@ana_123" in items[0]["title"]) is visible
    assert items[0]["ticker"] == ("PLTR" if visible else None)
    assert items[0]["thesis_version_id"] == (version_id if visible else None)
    assert items[0]["body"] == ""
    db.expire_all()
    assert ("@ana_123" in notice.title) is visible
    assert notice.body == ""
    assert ts.list_notifications(db)["notifications"] == items


def test_materialized_author_notice_does_not_keep_released_alias(engine):
    from app.models.entities import CommunityProfile, ThesisInvestorFollow, ThesisSocialNotification

    with _s(engine, 1, user="autor", username="ana_123") as owner:
        owner.add(CommunityProfile(user_id="autor", username="ana_123", profile_public=True))
        owner.commit()
    db = _s(engine, 2)
    db.add(ThesisInvestorFollow(user_id="u", followed_tenant_id=1, followed_user_id="autor"))
    db.commit()
    _publish(engine)
    original = ts.list_notifications(db)["notifications"]
    assert len(original) == 1 and original[0]["title"] == "@ana_123 publicó la tesis de PLTR (v1)"

    with _s(engine, 1, user="autor", username="ana") as owner:
        owner.query(CommunityProfile).one().username = "ana"
        owner.commit()
    current = ts.list_notifications(db)["notifications"]
    assert len(current) == 1 and "@" not in current[0]["title"]
    assert current[0]["id"] == original[0]["id"]
    assert "@" not in db.query(ThesisSocialNotification).one().title


@pytest.mark.parametrize(
    ("locale", "title", "warning"),
    [
        ("es", "Nueva versión de la tesis de PLTR (v2)", "El comentario está vacío."),
        ("es-ES", "Nueva versión de la tesis de PLTR (v2)", "El comentario está vacío."),
        ("en-US", "New version of the PLTR thesis (v2)", "The comment is empty."),
        ("xx", "Nueva versión de la tesis de PLTR (v2)", "El comentario está vacío."),
    ],
)
def test_inbox_and_validation_use_request_language(engine, monkeypatch, locale, title, warning):
    from app.core import i18n

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    _publish(engine)
    db = _s(engine, 2)
    ts.subscribe(db, "PLTR")
    _publish(engine, version=2)
    original = ts.list_notifications(db)["notifications"][0]
    token = i18n.set_language_scope(locale)
    try:
        shown = ts.list_notifications(db)["notifications"][0]
        assert shown["title"] == title
        assert shown["id"] == original["id"]
        assert shown["body"] == ""
        with pytest.raises(tc.CommentError) as exc:
            tc.validate_body(" ")
        assert exc.value.detail == warning
    finally:
        i18n.reset_language_scope(token)
    assert ts.list_notifications(db)["notifications"] == [original]


def test_title_changes_language_without_touching_message_or_revealing_hidden_text(engine, monkeypatch):
    from app.core import i18n
    from app.models.entities import CompanyPost
    from app.services import company_forum as forum

    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    db = _s(engine, 2, username="ana")
    body = "El fondo publico comento las cifras del año en una entrevista."
    mine = forum.publish(db, "PLTR", "¿Cómo ves los ingresos del próximo año?", None)
    reply = forum.publish(_s(engine, 3, username="marco"), "PLTR", body, reply_to=mine["id"])
    shown = ts.list_notifications(db)["notifications"][0]
    assert shown["title"] == "@marco respondió a tu mensaje en el foro de PLTR"
    assert shown["body"] == body
    token = i18n.set_language_scope("en")
    try:
        translated = ts.list_notifications(db)["notifications"][0]
        assert translated["title"] == "@marco replied to your post in the PLTR forum"
        assert translated["body"] == body
        with _s(engine, 3) as author:
            post = author.get(CompanyPost, reply["id"])
            post.status, post.body = "removed", ""
            author.commit()
        hidden = ts.list_notifications(db)["notifications"][0]
        assert hidden["title"] == "A forum post is no longer available"
        assert hidden["body"] == ""
    finally:
        i18n.reset_language_scope(token)
    assert ts.list_notifications(db)["notifications"][0]["title"] == "Un mensaje del foro ya no está disponible"


def test_plain_language_in_collection_and_copy_limits(engine, monkeypatch):
    _publish(engine)
    db = _s(engine, 2)
    with pytest.raises(ts.SocialError) as exc:
        ts.create_collection(db, " ", "", "private")
    assert exc.value.detail == "El nombre de la colección no puede quedar en blanco."
    monkeypatch.setattr(ts, "MAX_FORKS_PER_DAY", 0)
    with pytest.raises(ts.SocialError) as exc:
        ts.fork_thesis(db, "PLTR")
    assert exc.value.status_code == 429
    assert exc.value.detail == "Has alcanzado el límite diario de copias de tesis."


def test_daily_follow_limit_explains_itself_without_internal_terms(engine, monkeypatch):
    from app.models.entities import Portfolio, Position

    _publish(engine)
    db = _s(engine, 1, username="ana")
    portfolio = Portfolio(name="Prueba")
    db.add(portfolio)
    db.flush()
    db.add(Position(portfolio_id=portfolio.id, company_id=1, quantity=10))
    db.commit()
    comment = tc.create_comment(db, "PLTR", "El margen sigue siendo razonable.")
    monkeypatch.setattr(tc, "MAX_NEW_FOLLOWS_PER_DAY", 0)
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(_s(engine, 2), comment["id"])
    assert exc.value.status_code == 429
    assert exc.value.detail == "Hoy ya has alcanzado el límite de nuevos seguimientos."


@pytest.fixture
def notified_comment(engine):
    from app.models.entities import Portfolio, Position, ThesisInvestorFollow

    version_id = _publish(engine)
    reader = _s(engine, 2, username="seguidor")
    reader.add(ThesisInvestorFollow(user_id="u", followed_tenant_id=3, followed_user_id="u"))
    reader.commit()
    author = _s(engine, 3, username="autor")
    pf = Portfolio(name="Main")
    author.add(pf)
    author.flush()
    author.add(Position(portfolio_id=pf.id, company_id=1, quantity=10))
    author.commit()
    comment = tc.create_comment(author, "PLTR", "Primera opinión sobre el margen.")
    yield reader, author, version_id, comment["id"]
    author.close()
    reader.close()


def test_comment_notification_follows_edit_without_keeping_the_old_text(notified_comment):
    from app.models.entities import ThesisSocialNotification

    reader, author, _, _ = notified_comment
    first = ts.list_notifications(reader)["notifications"][0]
    assert first["body"] == "Primera opinión sobre el margen."
    assert ts.mark_notifications_read(reader)["marked_read"] == 1
    # Simula una copia materializada antes de la corrección.
    notice = reader.query(ThesisSocialNotification).one()
    notice.body = first["body"]
    reader.commit()
    tc.edit_comment(author, "PLTR", "Corrección sobre el margen de la empresa.")
    current = ts.list_notifications(reader)
    assert current["unread"] == 0
    assert [(row["id"], row["body"]) for row in current["notifications"]] == [
        (first["id"], "Corrección sobre el margen de la empresa."),
    ]
    reader.expire_all()
    assert notice.body == ""
    assert ts.list_notifications(reader) == current


def test_new_comment_notification_does_not_duplicate_the_body(notified_comment):
    from app.models.entities import ThesisSocialNotification

    reader, _, _, _ = notified_comment
    ts.list_notifications(reader)
    assert reader.query(ThesisSocialNotification).one().body == ""


@pytest.mark.parametrize("already_sent", [False, True])
def test_unpublished_thesis_never_exposes_its_comments(engine, notified_comment, already_sent):
    reader, _, version_id, _ = notified_comment
    if already_sent:
        assert ts.list_notifications(reader)["notifications"][0]["body"]
    with _s(engine, 1) as owner:
        owner.get(ThesisVersion, version_id).status = "draft"
        owner.commit()
    items = ts.list_notifications(reader)["notifications"]
    if already_sent:
        assert len(items) == 1 and items[0]["body"] == ""
        assert "autor" not in items[0]["title"]
        assert items[0]["ticker"] is items[0]["thesis_version_id"] is None
    else:
        assert items == []


def test_reposting_in_a_reused_row_does_not_rewrite_the_old_notice(notified_comment):
    reader, author, _, comment_id = notified_comment
    original = ts.list_notifications(reader)["notifications"][0]
    tc.delete_comment(author, "PLTR")
    new = tc.create_comment(author, "PLTR", "Otro comentario posterior al borrado.")
    assert new["id"] == comment_id
    items = ts.list_notifications(reader)["notifications"]
    assert [(row["id"], row["body"]) for row in items] == [(original["id"], "")]
    assert "autor" not in items[0]["title"]


@pytest.fixture
def parked_alias(engine, notified_comment):
    from app.models.entities import CommunityProfile
    from app.services import community_profiles as profiles
    from app.services import company_forum as forum

    reader, author, _, comment_id = notified_comment
    profiles.update_my_settings(author, "", True, False)
    ts.create_collection(author, "Estudio", visibility="public")
    ts.create_proposal(author, "PLTR", "Costes", "Revisaría la hipótesis de costes.")
    parent = forum.publish(reader, "PLTR", "¿Cómo ves los ingresos del próximo año?", None)
    reply = forum.publish(author, "PLTR", "Los ingresos crecieron el año pasado.", reply_to=parent["id"])
    post = forum.publish(author, "PLTR", "También revisaría el margen de la cotizada.", None)
    with _s(engine, 4, user="otra", username="autor") as new_owner:
        profiles.update_my_settings(new_owner, "", True, False)
    reader.expire_all()
    author.expire_all()
    parked = author.query(CommunityProfile).one().username
    assert parked.startswith("~")
    return reader, comment_id, reply["id"], post["id"], parked


@pytest.mark.parametrize("locale", ["es", "es-ES", "en-US"])
def test_parked_alias_never_leaves_the_social_inbox(engine, parked_alias, monkeypatch, locale):
    from app.core import i18n
    from app.models.entities import ThesisSocialNotification

    reader, _, _, _, parked = parked_alias
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope(locale)
    try:
        shown = ts.list_notifications(reader)
        keyed = {item["kind"]: item for item in shown["notifications"]}
        assert set(keyed) == {"author_comment", "author_forum_post", "forum_reply"}
        assert parked not in str(shown) and "@autor" not in str(shown)
        assert keyed["forum_reply"]["title"].startswith("An investor " if locale == "en-US" else "Un inversor ")
        assert keyed["author_forum_post"]["body"] == "También revisaría el margen de la cotizada."
        rows = reader.query(ThesisSocialNotification).all()
        assert not any(parked in row.title for row in rows)
        # Una fila heredada se sanea en el idioma de almacenamiento.
        for row in rows:
            row.title = f"@{parked} publicó una novedad"
        reader.commit()
        assert ts.list_notifications(reader) == shown
        reader.expire_all()
        assert not any(parked in row.title for row in rows)
    finally:
        i18n.reset_language_scope(token)


def test_parked_alias_stays_private_in_proposals_collections_and_comments(engine, parked_alias):
    from app.services import community_profiles as profiles

    reader, _, _, _, parked = parked_alias
    owner = _s(engine, 1)

    def shown():
        comment, = tc.list_comments(reader, "PLTR")["comments"]
        collection, = ts.list_collections(reader)["public_collections"]
        proposal, = ts.social_state(owner, "PLTR")["proposals"]
        return comment, collection, proposal

    comment, collection, proposal = shown()
    assert parked not in str((comment, collection, proposal))
    assert comment["author"] == tc.pseudonym(3, "u", 1)
    assert comment["followed"] and not comment["can_follow"]
    assert collection["author"] is None
    assert proposal["author"] != "autor" and proposal["body"] == "Revisaría la hipótesis de costes."
    with _s(engine, 3, username="autor_actual") as restored:
        profiles.my_settings(restored)
    reader.expire_all()
    owner.expire_all()
    assert [item["author"] for item in shown()] == ["autor_actual"] * 3
    assert shown()[0]["can_follow"]


def test_parked_author_can_be_unfollowed_but_not_followed_by_comment_or_post(parked_alias):
    from app.services import company_forum as forum

    reader, comment_id, _, post_id, _ = parked_alias
    assert not tc.unfollow_comment_author(reader, comment_id)["followed"]
    with pytest.raises(tc.CommentError) as first:
        tc.follow_comment_author(reader, comment_id)
    with pytest.raises(tc.CommentError) as second:
        forum.follow_post_author(reader, "PLTR", post_id)
    assert first.value.status_code == second.value.status_code == 422
    assert tc.list_comments(reader, "PLTR")["comments"][0]["followed"] is False


def test_notification_page_batches_comments_and_symbols(engine):
    from sqlalchemy import event

    from app.models.entities import ThesisComment, ThesisSocialNotification

    reader = _s(engine, 2)
    for company in (1, 2):
        version = _publish(engine, company=company)
        with _s(engine, 3) as author:
            comment = ThesisComment(thesis_version_id=version, company_id=company,
                                    user_id="u", body=f"Comentario {company}", author_username="autor")
            author.add(comment)
            author.commit()
            reader.add(ThesisSocialNotification(
                user_id="u", kind="author_comment", company_id=company, thesis_version_id=version,
                dedup_key=f"author_comment:{comment.id}", title="Aviso anterior", body="Texto anterior",
            ))
    reader.commit()
    queries = []

    def record(conn, cursor, statement, params, ctx, many):
        queries.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        shown = ts.list_notifications(reader)["notifications"]
    finally:
        event.remove(engine, "before_cursor_execute", record)
        reader.close()
    assert {(item["ticker"], item["body"]) for item in shown} == {
        ("PLTR", "Comentario 1"), ("MSFT", "Comentario 2"),
    }
    assert sum("FROM thesis_comments" in sql for sql in queries) == 1
    assert sum("FROM companies" in sql for sql in queries) == 1


@pytest.mark.parametrize("as_reply", [True, False])
def test_forum_notice_uses_visible_source_not_a_persisted_copy(engine, as_reply):
    from app.models.entities import CompanyPost, ThesisInvestorFollow, ThesisSocialNotification
    from app.services import company_forum as forum

    reader = _s(engine, 2, username="ana")
    author = _s(engine, 3, username="marco")
    parent_id = None
    if as_reply:
        parent_id = forum.publish(reader, "PLTR", "¿Cómo ves los ingresos del próximo año?", None)["id"]
    else:
        reader.add(ThesisInvestorFollow(user_id="u", followed_tenant_id=3, followed_user_id="u"))
        reader.commit()
    body = "El margen sigue creciendo en el negocio internacional."
    post = forum.publish(author, "PLTR", body, reply_to=parent_id)
    notice, = ts.list_notifications(reader)["notifications"]
    assert notice["kind"] == ("forum_reply" if as_reply else "author_forum_post")
    assert notice["forum_post_id"] == post["id"]
    assert notice["body"] == body
    row = reader.query(ThesisSocialNotification).one()
    assert row.body == ""
    # No mostrar el texto de un aviso de antes de este cambio ni volver a guardarlo.
    row.body = "Texto anterior de otra versión del mensaje."
    reader.commit()
    assert ts.list_notifications(reader)["notifications"][0]["body"] == body
    reader.expire_all()
    assert row.body == ""
    # Retirar y restaurar el mensaje no convierte el aviso anonimizado en
    # otra copia del original.
    for status in ("hidden", "visible"):
        author.get(CompanyPost, post["id"]).status = status
        author.commit()
        current, = ts.list_notifications(reader)["notifications"]
        assert current["id"] == notice["id"]
        assert current["forum_post_id"] is current["ticker"] is None
        assert current["body"] == ""
        assert "marco" not in current["title"]


@pytest.mark.parametrize("decision_note", ["Ha cambiado el escenario de costes.", ""])
def test_proposal_notice_displays_only_the_current_title_or_decision(engine, decision_note):
    from app.models.entities import ThesisSocialNotification

    version_id = _publish(engine)
    owner = _s(engine, 1)
    proposer = _s(engine, 2, username="ana")
    title = "Revisar el margen previsto."
    proposal = ts.create_proposal(proposer, "PLTR", title, "La evolución de los costes ha cambiado.")
    ts.decide_proposal(owner, proposal["id"], "accept", decision_note)
    for reader, source in ((owner, title), (proposer, decision_note or title)):
        current, = ts.list_notifications(reader)["notifications"]
        assert current["body"] == source
        row = reader.query(ThesisSocialNotification).filter_by(tenant_id=reader.info["tenant_id"]).one()
        assert row.body == ""
        row.body = "Contenido antiguo."
        reader.commit()
        assert ts.list_notifications(reader)["notifications"][0]["body"] == source
        reader.expire_all()
        assert row.body == ""
    owner.get(ThesisVersion, version_id).status = "draft"
    owner.commit()
    for reader in (owner, proposer):
        current, = ts.list_notifications(reader)["notifications"]
        assert current["title"] == "Una propuesta ya no está disponible"
        assert current["ticker"] is current["thesis_version_id"] is None
        assert current["body"] == ""


def test_proposal_without_published_thesis_creates_no_new_notices(engine):
    version_id = _publish(engine)
    owner = _s(engine, 1)
    proposer = _s(engine, 2, username="ana")
    proposal = ts.create_proposal(proposer, "PLTR", "Revisión.", "Falta actualizar la previsión.")
    ts.decide_proposal(owner, proposal["id"], "reject", "Se ha revisado.")
    owner.get(ThesisVersion, version_id).status = "draft"
    owner.commit()
    for reader in (owner, proposer):
        assert ts.list_notifications(reader) == {"unread": 0, "notifications": []}


@pytest.mark.parametrize("missing", ["version", "recipient", "decision", "identity"])
def test_legacy_proposal_notice_requires_the_original_recipient_and_version(engine, missing):
    from app.models.entities import ThesisSocialNotification

    version = _publish(engine)
    proposal = ts.create_proposal(_s(engine, 2), "PLTR", "Revisión.", "Nueva estimación del margen.")
    ts.decide_proposal(_s(engine, 1), proposal["id"], "accept", "Revisión aprobada.")
    reader = _s(engine, 3 if missing == "recipient" else 2, user="otra" if missing == "identity" else "u")
    status = "rejected" if missing == "decision" else "accepted"
    row = ThesisSocialNotification(
        user_id=reader.info["user_id"], kind="proposal_decided", company_id=1,
        thesis_version_id=None if missing == "version" else version,
        dedup_key=f"proposal_decided:{proposal['id']}:{status}", title="Propuesta", body="Nota anterior.",
    )
    reader.add(row)
    reader.commit()
    stored_id = row.id
    items = ts.list_notifications(reader)["notifications"]
    old, = [item for item in items if item["id"] == stored_id]
    assert old["title"] == "Una propuesta ya no está disponible"
    assert old["ticker"] is old["thesis_version_id"] is None
    assert old["body"] == ""
    reader.expire_all()
    assert row.body == ""


def test_collections_load_all_authorized_items_together_preserving_order_and_empty_lists(engine):
    from sqlalchemy import event

    _publish(engine)
    _publish(engine, company=2)
    owner = _s(engine, 1)
    reader = _s(engine, 2)
    for author, name, visibility in (
        (reader, "Vacía", "private"),
        (reader, "Mi lista", "private"),
        (owner, "No compartida", "private"),
        (owner, "Compartida", "public"),
    ):
        group = ts.create_collection(author, name, "", visibility)
        if name != "Vacía":
            for ticker in ("MSFT", "PLTR"):
                ts.add_to_collection(author, ticker, group["id"])
    calls = []

    def record(conn, cursor, statement, params, ctx, many):
        if statement.lstrip().upper().startswith("SELECT"):
            calls.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        shown = ts.list_collections(reader)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert [group["name"] for group in shown["collections"]] == ["Vacía", "Mi lista"]
    assert [group["name"] for group in shown["public_collections"]] == ["Compartida"]
    assert shown["collections"][0]["items"] == []
    for group in (shown["collections"][1], shown["public_collections"][0]):
        assert [(item["ticker"], item["saved_version"]) for item in group["items"]] == [
            ("MSFT", 1), ("PLTR", 1),
        ]
        assert all("user_id" not in item and "tenant_id" not in item for item in group["items"])
    assert sum("FROM thesis_collection_items" in stmt for stmt in calls) == 1
    assert not any("FROM companies" in stmt for stmt in calls)


def test_overview_subscriptions_do_not_reload_each_row_after_inbox_commit(engine):
    from sqlalchemy import event

    from app.models.entities import ThesisSubscription

    reader = _s(engine, 2)
    for company in (1, 2):
        reader.add(ThesisSubscription(user_id="u", company_id=company, baseline_version=company))
    reader.commit()
    calls = []

    def record(conn, cursor, statement, params, ctx, many):
        calls.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        subs = ts.social_overview(reader)["subscriptions"]
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert {(s["ticker"], s["company_id"], s["baseline_version"]) for s in subs} == {
        ("PLTR", 1, 1), ("MSFT", 2, 2),
    }
    assert all(s["created_at"] for s in subs)
    assert sum("FROM thesis_subscriptions" in sql for sql in calls) == 2  # vista y avisos
    assert not any("FROM companies" in sql for sql in calls)


def test_subscriptions_only_check_metadata_and_latest_published_per_company(engine):
    from sqlalchemy import event

    from app.models.entities import ThesisSubscription

    reader = _s(engine, 2)
    for company, ticker in ((1, "PLTR"), (2, "MSFT")):
        _publish(engine, company=company)
        ts.subscribe(reader, ticker)
    # La última versión recordada no puede desviar el seguimiento a otra
    # empresa ni dejar como umbral el número de un tercero.
    foreign_id = _publish(engine, tenant=3, company=1, version=70)
    for sub in reader.query(ThesisSubscription).all():
        sub.last_notified_thesis_version_id = foreign_id
    reader.commit()
    latest = set()
    for company in (1, 2):
        _publish(engine, company=company, version=2)
        latest.add(_publish(engine, company=company, version=3))
        _publish(engine, company=company, version=4, status="draft")
    queries = []

    def record(conn, cursor, statement, params, ctx, many):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        shown = ts.list_notifications(reader)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert shown["unread"] == 2
    assert {row["thesis_version_id"] for row in shown["notifications"]} == latest
    assert {row["ticker"] for row in shown["notifications"]} == {"PLTR", "MSFT"}
    assert all(row["body"] == "" for row in shown["notifications"])
    assert not any("thesis_markdown" in sql or "executive_summary" in sql for sql in queries)
    # Una consulta para las novedades y una para validar las versiones
    # de la página. Las propuestas también hacen JOIN, no cargan versiones.
    assert sum("FROM thesis_versions" in sql or "FROM thesis_subscriptions" in sql
               for sql in queries) == 2
    assert ts.list_notifications(reader) == shown
    assert {sub.last_notified_thesis_version_id for sub in reader.query(ThesisSubscription)} == latest


def test_no_updates_without_a_matching_baseline_or_after_unsubscribe(engine):
    from app.models.entities import ThesisSubscription

    reader = _s(engine, 2)
    _publish(engine, company=1)
    other = _publish(engine, company=2)
    ts.subscribe(reader, "PLTR")
    ts.subscribe(reader, "MSFT")
    reader.query(ThesisSubscription).filter_by(company_id=1).one().baseline_thesis_version_id = other
    ts.unsubscribe(reader, "MSFT")
    for company in (1, 2):
        _publish(engine, company=company, version=2)
    assert ts.list_notifications(reader)["notifications"] == []


def test_subscriptions_ignore_old_versions_and_deduplicate_if_watermark_is_lost(engine):
    from app.models.entities import ThesisSubscription

    base = _publish(engine)
    _publish(engine, version=2)
    reader = _s(engine, 2)
    reader.add(ThesisSubscription(user_id="u", company_id=1, baseline_thesis_version_id=base,
                                  baseline_version=1))
    reader.commit()
    assert ts.list_notifications(reader)["notifications"] == []
    newest = _publish(engine, version=3)
    first = ts.list_notifications(reader)
    assert first["unread"] == 1
    assert ts.mark_notifications_read(reader)["marked_read"] == 1
    reader.query(ThesisSubscription).one().last_notified_thesis_version_id = None
    reader.commit()
    current = ts.list_notifications(reader)
    assert current["unread"] == 0
    assert [row["id"] for row in current["notifications"]] == [first["notifications"][0]["id"]]
    assert reader.query(ThesisSubscription).one().last_notified_thesis_version_id == newest


def test_follow_notices_apply_visibility_and_per_author_limit_before_reading_texts(engine):
    from datetime import timedelta

    from sqlalchemy import event

    from app.models.entities import (
        CommunityProfile,
        CompanyPost,
        ThesisComment,
        ThesisInvestorFollow,
        ThesisSocialNotification,
    )

    now = ts._now()
    reader = _s(engine, 2)
    for author in (1, 3):
        reader.add(ThesisInvestorFollow(user_id="u", followed_tenant_id=author, followed_user_id="writer",
                                        created_at=now - timedelta(days=20)))
    reader.commit()
    expected = set()
    for tenant in (1, 3, 4):
        name = f"autor_{tenant}"
        with _s(engine, tenant, user="writer", username=name) as writer:
            writer.add(CommunityProfile(user_id="writer", username=name, profile_public=tenant != 3))
            for v in range(1, 13):
                at = now - timedelta(days=13 - v)
                version = ThesisVersion(company_id=1, version=v, status="draft" if v == 12 else "published",
                                        thesis_markdown="Texto", executive_summary="Resumen", created_at=at)
                writer.add(version)
                writer.flush()
                comment = ThesisComment(user_id="writer", company_id=1, thesis_version_id=version.id,
                                        author_username=name, body=f"Comentario de {name} {v}", created_at=at)
                post = CompanyPost(user_id="writer", company_id=1, author_username=name,
                                   body=f"Mensaje de {name} {v}", status="hidden" if v == 12 else "visible",
                                   created_at=at)
                writer.add_all([comment, post])
                writer.flush()
                if tenant != 4 and 2 <= v <= 11:
                    if tenant == 1:
                        expected.add(f"author_thesis:{version.id}")
                    expected.update((f"author_comment:{comment.id}", f"author_forum_post:{post.id}"))
            writer.commit()
    calls = []

    def record(conn, cursor, statement, params, ctx, many):
        if statement.lstrip().upper().startswith("SELECT"):
            calls.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        shown = ts.list_notifications(reader)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert shown["unread"] == len(expected) == 50
    notices = reader.query(ThesisSocialNotification).all()
    assert {row.dedup_key for row in notices} == expected
    assert not any(row.body for row in notices)
    assert not any("thesis_markdown" in sql or "executive_summary" in sql for sql in calls)
    assert len(calls) < 30
    assert ts.list_notifications(reader) == shown


def test_follow_activity_filters_the_actor_and_cutoff_before_limiting(engine):
    from datetime import timedelta

    from app.models.entities import CompanyPost, ThesisInvestorFollow

    now = ts._now()
    reader = _s(engine, 2)
    reader.add(ThesisInvestorFollow(user_id="u", followed_tenant_id=1, followed_user_id="writer",
                                    created_at=now - timedelta(days=2)))
    reader.commit()
    with _s(engine, 1) as writer:
        for actor, days in (("writer", 3), ("other", 1), ("writer", 1)):
            writer.add(CompanyPost(company_id=1, user_id=actor, author_username=actor,
                                   body=f"Opinión de {actor} · día {days}", created_at=now - timedelta(days=days)))
        writer.commit()
    result = ts.list_notifications(reader)
    assert [row["body"] for row in result["notifications"]] == ["Opinión de writer · día 1"]
    assert ts.list_notifications(_s(engine, 2, user="otra"))["notifications"] == []


@pytest.mark.parametrize("existing", [None, "forum_reply", "author_forum_post"])
def test_same_reply_from_followed_author_notifies_the_reader_once(engine, existing):
    from app.models.entities import ThesisInvestorFollow, ThesisSocialNotification
    from app.services import company_forum as forum

    reader = _s(engine, 2, username="ana")
    author = _s(engine, 3, username="marco")
    reader.add(ThesisInvestorFollow(user_id="u", followed_tenant_id=3, followed_user_id="u"))
    reader.commit()
    mine = forum.publish(reader, "PLTR", "¿Cómo ves los ingresos del próximo año?", None)
    reply = forum.publish(author, "PLTR", "El margen sigue creciendo en el negocio internacional.",
                          reply_to=mine["id"])
    post = forum.publish(author, "PLTR", "Sobre el otro tema, las cuentas llegan esta semana.", None)
    if existing:
        reader.add(ThesisSocialNotification(user_id="u", kind=existing, dedup_key=f"{existing}:{reply['id']}",
                                            title="@marco publicó un mensaje", read_at=ts._now(), company_id=1))
        reader.commit()
    result = ts.list_notifications(reader)
    assert result["unread"] == (1 if existing else 2)
    assert len(result["notifications"]) == 2
    assert {row["forum_post_id"]: row["kind"] for row in result["notifications"]} == {
        reply["id"]: existing or "forum_reply",
        post["id"]: "author_forum_post",
    }
    assert ts.list_notifications(reader) == result


def test_followed_reply_outside_recent_replies_is_not_lost_or_resent(engine):
    from datetime import timedelta

    from app.models.entities import CompanyPost, ThesisInvestorFollow, ThesisSocialNotification
    from app.services import company_forum as forum

    reader = _s(engine, 2, username="ana")
    mine = forum.publish(reader, "PLTR", "¿Cómo ves los ingresos del próximo año?", None)
    now = ts._now()
    reader.add(ThesisInvestorFollow(user_id="u", followed_tenant_id=3, followed_user_id="u",
                                    created_at=now - timedelta(hours=2)))
    reader.commit()
    with _s(engine, 3) as author:
        older = CompanyPost(user_id="u", author_username="marco", company_id=1, reply_to_id=mine["id"],
                            body="Los ingresos suben.", created_at=now - timedelta(hours=1))
        author.add(older)
        author.commit()
        older_id = older.id
    with _s(engine, 4) as other:
        for i in range(20):
            other.add(CompanyPost(user_id="u", author_username="nuria", company_id=1, reply_to_id=mine["id"],
                                  body=f"Respuesta reciente {i}", created_at=now - timedelta(minutes=i)))
        other.commit()
    first = ts.list_notifications(reader)
    assert first["unread"] == 21
    assert {row["forum_post_id"] for row in first["notifications"] if row["kind"] == "author_forum_post"} == {older_id}

    # Al retirar una respuesta más reciente, la anterior entra en el top 20:
    # ya se notificó por seguimiento, así que no debe volver como respuesta.
    with _s(engine, 4) as other:
        other.query(CompanyPost).filter_by(tenant_id=4).first().status = "removed"
        other.commit()
    assert ts.list_notifications(reader)["unread"] == 21
    assert reader.query(ThesisSocialNotification).count() == 21


def test_retired_update_has_no_destination_even_if_the_version_is_republished(engine):
    from app.models.entities import ThesisSocialNotification

    _publish(engine)
    db = _s(engine, 2)
    ts.subscribe(db, "PLTR")
    new_version = _publish(engine, version=2)
    visible, = ts.list_notifications(db)["notifications"]
    assert (visible["ticker"], visible["thesis_version_id"]) == ("PLTR", new_version)
    for status in ("draft", "published"):
        with _s(engine, 1) as owner:
            owner.get(ThesisVersion, new_version).status = status
            owner.commit()
        retired, = ts.list_notifications(db)["notifications"]
        assert retired["id"] == visible["id"] and retired["read"] is False
        assert retired["ticker"] is retired["thesis_version_id"] is None
        assert retired["title"] == "Una tesis que seguías ya no está publicada"
    # No se borra el vínculo interno ni se reactiva un duplicado al releer.
    row = db.query(ThesisSocialNotification).one()
    assert row.thesis_version_id == new_version


def test_demo_e2e_collections_never_look_like_member_activity(engine, monkeypatch):
    """Colecciones públicas demo/E2E: fuera sin opt-in (autor, nombre o
    descripción de prueba), detrás y visibles con opt-in; lo propio de
    prueba tampoco se pinta en la bandeja ni en «guardar en»."""
    _publish(engine)
    real = _s(engine, 2, username="ana")
    ts.create_collection(real, "Calidad Europa", "Tesis sólidas", "public")
    demo = _s(engine, 3, username="demo_lucia")
    ts.create_collection(demo, "Cartera modelo", "", "public")
    prueba = _s(engine, 4, username="prueba_e2e_gerarai")
    ts.create_collection(prueba, "Seguimiento", "", "public")
    # Cuenta real probando: el nombre/descripción de prueba también cae.
    ts.create_collection(real, "[E2E] colección", "", "public")
    ts.create_collection(real, "Ideas", "E2E probando la bandeja", "public")
    # «Prueba de dividendos» es contenido real, no una prueba.
    ts.create_collection(real, "Prueba de dividendos", "", "public")
    reader = _s(engine, 1, username="lector")
    shown = ts.list_collections(reader)
    assert [row["name"] for row in shown["public_collections"]] == [
        "Prueba de dividendos", "Calidad Europa"]
    # Lo propio de prueba no se ve; lo propio real sí.
    mine = ts.list_collections(real)
    assert [row["name"] for row in mine["collections"]] == [
        "Calidad Europa", "Prueba de dividendos"]
    state = ts.social_state(real, "PLTR")
    assert [row["name"] for row in state["collections"]] == [
        "Calidad Europa", "Prueba de dividendos"]
    # Con opt-in demo vuelven, detrás de las reales.
    monkeypatch.setenv("COMMUNITY_DEMO_VISIBLE", "1")
    shown = ts.list_collections(reader)
    names = [row["name"] for row in shown["public_collections"]]
    assert names[:2] == ["Prueba de dividendos", "Calidad Europa"]
    assert set(names[2:]) == {
        "Cartera modelo", "Seguimiento", "[E2E] colección", "Ideas"}
