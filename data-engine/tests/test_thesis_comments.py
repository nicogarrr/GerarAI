"""Comentarios de titulares: solo con posicion, texto plano de 280, seudonimo,
reportes de tenants distintos que cuentan solo si son titulares, cola del
propietario, aislamiento entre tenants."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api.routes import thesis as routes
from app.models.entities import (
    Base,
    Portfolio,
    Position,
    Tenant,
    ThesisComment,
    ThesisCommentReport,
    ThesisVersion,
)
from app.services import thesis_comments as tc

_CO = ("INSERT INTO companies (ticker, name, exchange, currency, sector, industry, company_type,"
       " valuation_model, special_sources, special_risks, factor_tags, created_at, updated_at)"
       " VALUES ('{t}','{t}','NASDAQ','USD','Tech','Software','operating','standard_dcf',"
       "'[]','[]','[]','2026-11-09 00:00:00','2026-11-09 00:00:00')")
GOOD = "Tesis razonable, aunque el margen depende de la recompra de acciones."


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with eng.connect() as conn:
        conn.execute(text(_CO.format(t="PLTR")))
        conn.execute(text(_CO.format(t="MSFT")))
        conn.commit()
    with Session(eng) as db:
        db.add_all([Tenant(external_id=f"t{i}", name=f"t{i}") for i in range(1, 7)])
        db.add(Tenant(external_id="manual-demo", name="demo"))
        db.commit()
    yield eng
    eng.dispose()


def _s(engine, tenant, user="u", username="inversor_1"):
    db = Session(engine)
    db.info["tenant_id"], db.info["user_id"] = tenant, user
    # Comentar exige nombre publico firmado (fase 3): las sesiones de prueba
    # lo llevan por defecto; los casos del gate lo quitan explicitamente.
    if username is not None:
        db.info["username"] = username
    return db


def _publish(engine, tenant=1, company=1):
    with Session(engine) as db:
        db.info["tenant_id"] = tenant
        row = ThesisVersion(company_id=company, version=1, status="published",
                            thesis_markdown="m", executive_summary="s")
        db.add(row)
        db.commit()
        return row.id


def _hold(engine, tenant, company=1, qty=10):
    db = _s(engine, tenant)
    pf = Portfolio(name="Main")
    db.add(pf)
    db.flush()
    db.add(Position(portfolio_id=pf.id, company_id=company, quantity=qty))
    db.commit()
    db.close()


def _setup(engine, holders=(1, 2, 3, 4, 5)):
    _publish(engine)
    for t in holders:
        _hold(engine, t)


def test_only_holders_can_comment_and_positions_in_other_companies_do_not_count(engine):
    _publish(engine)
    _hold(engine, 2, company=2)
    for tenant in (1, 2):
        with pytest.raises(tc.CommentError) as exc:
            tc.create_comment(_s(engine, tenant), "PLTR", GOOD)
        assert exc.value.status_code == 403
    _hold(engine, 1)
    out = tc.create_comment(_s(engine, 1), "PLTR", GOOD)
    assert out["body"] == GOOD and out["mine"] is True and out["label"] == tc.LABEL


def test_demo_tenant_cannot_comment(engine):
    _publish(engine)
    _hold(engine, 7)
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(_s(engine, 7), "PLTR", GOOD)
    assert exc.value.status_code == 403


def test_comment_requires_signed_public_username_but_vote_does_not(engine):
    from app.services import thesis_votes as tv

    _setup(engine, holders=(1,))
    for sin_nombre in (_s(engine, 1, username=None), _s(engine, 1, username="")):
        with pytest.raises(tc.CommentError) as exc:
            tc.create_comment(sin_nombre, "PLTR", GOOD)
        assert exc.value.status_code == 403
        assert "nombre de usuario" in exc.value.detail
        sin_nombre.close()
    # El voto no exige nombre publico.
    out = tv.cast_vote(_s(engine, 1, username=None), "PLTR")
    assert out["my_vote"] is True


@pytest.mark.parametrize("body,code", [
    ("", 422), ("   ", 422), (None, 422), ("x" * 281, 422),
    ("mira https://x.io ahora", 422), ("visita www.ejemplo.com ya", 422), ("entra en foo.com", 422),
    ("hola @alguien", 422), ("<b>negrita</b> texto", 422), ("[pulsa](http://a.b)", 422),
    ("texto en `codigo`", 422), ("**fuerte** texto", 422), ("文化 corrupto", 422),
])
def test_body_rules(engine, body, code):
    _setup(engine, holders=(1,))
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(_s(engine, 1), "PLTR", body)
    assert exc.value.status_code == code


def test_exactly_280_chars_and_whitespace_normalised(engine):
    _setup(engine, holders=(1,))
    base = ("La tesis parece razonable y los datos de ventas crecen con fuerza "
            "este trimestre aunque el margen sigue bajo presion por costes "
            "logisticos y el flujo de caja libre todavia no despega con "
            "claridad pese a las mejoras operativas recientes del equipo "
            "directivo y a la demanda estable en la region norte")
    base = base[:280].rstrip() + "n"  # exactamente 280 tras normalizar
    body = base.replace(" ", "  ", 1)
    assert len(base) == 280
    out = tc.create_comment(_s(engine, 1), "PLTR", body)
    assert len(out["body"]) == 280 and "  " not in out["body"]


def test_one_comment_per_user_and_version_and_race_is_409(engine, monkeypatch):
    _setup(engine, holders=(1,))
    tc.create_comment(_s(engine, 1), "PLTR", GOOD)
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(_s(engine, 1), "PLTR", GOOD)
    assert exc.value.status_code == 409
    # carrera: otro INSERT del mismo autor entre el chequeo y el commit
    other = _s(engine, 1, "other")
    real = tc._own

    def racing(db, thesis_id, tenant_id, user_id):
        out = real(db, thesis_id, tenant_id, user_id)
        if user_id == "other" and out is None:
            rival = _s(engine, 1, "other")
            rival.add(ThesisComment(thesis_version_id=thesis_id, company_id=1, user_id="other", body="rival"))
            rival.commit()
            rival.close()
        return out
    monkeypatch.setattr(tc, "_own", racing)
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(other, "PLTR", GOOD)
    assert exc.value.status_code == 409


def test_unauthenticated_and_missing_thesis(engine):
    _setup(engine, holders=(1,))
    for user in ("", None):
        with pytest.raises(tc.CommentError) as exc:
            tc.create_comment(_s(engine, 1, user), "PLTR", GOOD)
        assert exc.value.status_code == 401
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(_s(engine, 1), "NOPE", GOOD)
    assert exc.value.status_code == 404
    anon = Session(engine)
    assert tc.list_comments(anon, "PLTR")["comments"] == []
    with pytest.raises(tc.CommentError):
        tc.list_comments(anon, "NOPE")


def test_daily_cap_on_new_comments(engine, monkeypatch):
    _publish(engine)
    _hold(engine, 1)
    monkeypatch.setattr(tc, "MAX_NEW_COMMENTS_PER_DAY", 0)
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(_s(engine, 1), "PLTR", GOOD)
    assert exc.value.status_code == 429


def test_edit_only_inside_ten_minutes_and_delete_own(engine):
    _setup(engine, holders=(1,))
    tc.create_comment(_s(engine, 1), "PLTR", GOOD)
    out = tc.edit_comment(_s(engine, 1), "PLTR", "Texto corregido sin enlaces.")
    assert out["body"] == "Texto corregido sin enlaces." and out["edited"] is True
    with Session(engine) as raw:
        raw.execute(text("update thesis_comments set created_at = :t"),
                    {"t": (datetime.now(UTC) - timedelta(minutes=11)).isoformat(sep=" ")})
        raw.commit()
    with pytest.raises(tc.CommentError) as exc:
        tc.edit_comment(_s(engine, 1), "PLTR", "Otro texto valido.")
    assert exc.value.status_code == 409
    with pytest.raises(tc.CommentError) as exc:
        tc.edit_comment(_s(engine, 2), "PLTR", "No es mio.")
    assert exc.value.status_code == 404
    assert tc.delete_comment(_s(engine, 2), "PLTR") == {"deleted": False}
    assert tc.delete_comment(_s(engine, 1), "PLTR") == {"deleted": True}
    assert tc.list_comments(_s(engine, 1), "PLTR")["comments"] == []


def test_pseudonym_stable_per_company_and_unlinkable_across_companies(engine):
    assert tc.pseudonym(1, "a", 1) == tc.pseudonym(1, "a", 1)
    assert tc.pseudonym(1, "a", 1) != tc.pseudonym(1, "a", 2)
    assert tc.pseudonym(1, "a", 1) != tc.pseudonym(2, "a", 1)
    assert tc.pseudonym(1, "a", 1).startswith("Inversor #")


def test_new_comment_shows_frozen_public_username(engine):
    _setup(engine, holders=(1, 2))
    tc.create_comment(_s(engine, 1, "u1", username="inversor_1"), "PLTR", GOOD)
    seen = tc.list_comments(_s(engine, 2), "PLTR")
    assert seen["comments"][0]["author"] == "inversor_1"


def test_comment_without_frozen_name_keeps_pseudonym(engine):
    # Comentarios anteriores a la fase 3 (author_username NULL): seudónimo.
    _setup(engine, holders=(1,))
    thesis_id = tc.votable_thesis(_s(engine, 1), "PLTR").id
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        db.add(ThesisComment(thesis_version_id=thesis_id, company_id=1,
                             user_id="viejo", body="comentario anterior al cambio"))
        db.commit()
    seen = tc.list_comments(_s(engine, 1), "PLTR")
    assert seen["comments"][0]["author"] == tc.pseudonym(1, "viejo", 1)
    assert seen["comments"][0]["author"].startswith("Inversor #")


def test_username_is_frozen_at_creation_not_at_read(engine):
    _setup(engine, holders=(1,))
    tc.create_comment(_s(engine, 1, "u1", username="nombre_a"), "PLTR", GOOD)
    # Tras renombrar, lo ya escrito conserva el nombre con que se publicó.
    seen = tc.list_comments(_s(engine, 1, "u1", username="nombre_b"), "PLTR")
    assert seen["comments"][0]["author"] == "nombre_a"


def test_list_shows_comments_across_tenants_without_identities(engine):
    _setup(engine, holders=(1, 2))
    tc.create_comment(_s(engine, 1, "secret-user"), "PLTR", GOOD)
    seen = tc.list_comments(_s(engine, 2), "PLTR")
    assert len(seen["comments"]) == 1 and seen["comments"][0]["mine"] is False
    blob = repr(seen)
    assert "secret-user" not in blob and "tenant" not in blob and "company_id" not in blob
    assert tc.list_comments(_s(engine, 1, "secret-user"), "PLTR")["comments"][0]["mine"] is True
    assert tc.list_comments(_s(engine, 1, "another"), "PLTR")["comments"][0]["mine"] is False


def _comment(engine):
    return tc.create_comment(_s(engine, 1), "PLTR", GOOD)["id"]


def test_report_validation_and_own_tenant(engine):
    _setup(engine)
    cid = _comment(engine)
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(_s(engine, 2), cid, "no-existe")
    assert exc.value.status_code == 422
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(_s(engine, 1, "mate"), cid, "spam")
    assert exc.value.status_code == 403
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(_s(engine, 2), 999, "spam")
    assert exc.value.status_code == 404
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(_s(engine, 2, ""), cid, "spam")
    assert exc.value.status_code == 401


def test_three_holder_tenants_hide_but_one_tenant_many_accounts_do_not(engine):
    _setup(engine)
    cid = _comment(engine)
    for user in ("a", "b", "c", "d"):  # cuatro cuentas de UN tenant = un reporte
        tc.report_comment(_s(engine, 2, user), cid, "spam")
    assert tc.list_comments(_s(engine, 3), "PLTR")["comments"]
    tc.report_comment(_s(engine, 3), cid, "abuso")
    assert tc.list_comments(_s(engine, 4), "PLTR")["comments"]
    tc.report_comment(_s(engine, 4), cid, "datos_falsos")
    assert tc.list_comments(_s(engine, 5), "PLTR")["comments"] == []
    mine = tc.list_comments(_s(engine, 1), "PLTR")["comments"]
    assert mine and mine[0]["status"] == "hidden"


def test_reports_from_non_holder_tenants_are_stored_but_do_not_hide(engine):
    _setup(engine, holders=(1,))
    cid = _comment(engine)
    for tenant in (2, 3, 4, 5):
        tc.report_comment(_s(engine, tenant), cid, "spam")
    with Session(engine) as raw:
        assert raw.execute(text("select count(*) from thesis_comment_reports")).scalar() == 4
    assert tc.list_comments(_s(engine, 6), "PLTR")["comments"]


def test_report_cap_per_user(engine, monkeypatch):
    _setup(engine)
    cid = _comment(engine)
    monkeypatch.setattr(tc, "MAX_REPORTS_PER_DAY", 0)
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(_s(engine, 2), cid, "spam")
    assert exc.value.status_code == 429


def test_report_cap_uses_real_constant_of_twenty(engine):
    """El tope real es 20/dia por usuario, sin parchear la constante."""
    _setup(engine)
    for i in range(tc.MAX_REPORTS_PER_DAY + 1):
        tc.create_comment(_s(engine, 1, f"w{i}"), "PLTR", GOOD)
    s = _s(engine, 2)
    from sqlalchemy import select as _sel
    ids = list(s.scalars(_sel(ThesisComment.id).execution_options(include_all_tenants=True)))
    assert len(ids) == tc.MAX_REPORTS_PER_DAY + 1 == 21
    for cid in ids[: tc.MAX_REPORTS_PER_DAY]:
        assert tc.report_comment(s, cid, "spam") == {"reported": True}
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(s, ids[-1], "spam")
    assert exc.value.status_code == 429


def test_report_race_is_idempotent(engine, monkeypatch):
    _setup(engine)
    cid = _comment(engine)
    real = tc._holds_position

    def racing(db, company_id):
        if db.info["tenant_id"] == 2:
            rival = _s(engine, 2, "other")
            rival.add(ThesisCommentReport(comment_id=cid, user_id="other", reason="spam", reporter_is_holder=True))
            rival.commit()
            rival.close()
        return real(db, company_id)
    monkeypatch.setattr(tc, "_holds_position", racing)
    assert tc.report_comment(_s(engine, 2), cid, "spam") == {"reported": True}


def _owner(monkeypatch, value="owner"):
    class S:
        global_alert_owner_user_id = value
        research_auth_secret = "s"
    monkeypatch.setattr(tc, "get_settings", lambda: S)


def _make_owner_tenant(engine, tenant_id=6, external_id="owner"):
    """El propietario real: su tenant tiene como external_id su id de usuario
    (lib/auth/research-identity.ts firma tenant == user.id)."""
    with Session(engine) as raw:
        raw.execute(text("UPDATE tenants SET external_id=:e WHERE id=:i"), {"e": external_id, "i": tenant_id})
        raw.commit()


def test_review_queue_and_moderation_are_owner_only(engine, monkeypatch):
    _setup(engine)
    _make_owner_tenant(engine)
    cid = _comment(engine)
    for t in (2, 3, 4):
        tc.report_comment(_s(engine, t), cid, "spam")
    _owner(monkeypatch)
    with pytest.raises(tc.CommentError) as exc:
        tc.review_queue(_s(engine, 1, "not-owner"))
    assert exc.value.status_code == 403
    _owner(monkeypatch, "")
    with pytest.raises(tc.CommentError) as exc:
        tc.review_queue(_s(engine, 1, "owner"))
    assert exc.value.status_code == 403
    _owner(monkeypatch)
    queue = tc.review_queue(_s(engine, 6, "owner"))["hidden"]
    assert queue[0]["id"] == cid and queue[0]["reports"] == {"spam": 3}
    with pytest.raises(tc.CommentError) as exc:
        tc.moderate(_s(engine, 6, "owner"), cid, "borrar-todo")
    assert exc.value.status_code == 422
    with pytest.raises(tc.CommentError) as exc:
        tc.moderate(_s(engine, 6, "owner"), 999, "restore")
    assert exc.value.status_code == 404
    with pytest.raises(tc.CommentError):
        tc.moderate(_s(engine, 1, "not-owner"), cid, "restore")
    assert tc.moderate(_s(engine, 6, "owner"), cid, "restore") == {"id": cid, "status": "visible"}
    assert tc.list_comments(_s(engine, 5), "PLTR")["comments"]
    # restaurado: los reportes anteriores no lo vuelven a ocultar
    tc.report_comment(_s(engine, 5), cid, "spam")
    assert tc.list_comments(_s(engine, 6), "PLTR")["comments"]
    assert tc.moderate(_s(engine, 6, "owner"), cid, "remove") == {"id": cid, "status": "removed"}
    assert tc.list_comments(_s(engine, 1), "PLTR")["comments"] == []
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(_s(engine, 2), cid, "spam")
    assert exc.value.status_code == 404


def test_routes_map_errors_and_success(engine, monkeypatch):
    _setup(engine, holders=(1, 2))
    db = _s(engine, 1)
    out = routes.thesis_comment_create("PLTR", routes.CommentIn(body=GOOD), db)
    assert routes.thesis_comments_list("PLTR", db)["comments"][0]["id"] == out["id"]
    assert routes.thesis_comment_edit("PLTR", routes.CommentIn(body="Editado ok."), db)["body"] == "Editado ok."
    assert routes.thesis_comment_report(out["id"], routes.ReportIn(reason="spam"), _s(engine, 2)) == {"reported": True}
    _owner(monkeypatch)
    _make_owner_tenant(engine, 1)
    assert routes.thesis_comments_review(_s(engine, 1, "owner")) == {"hidden": []}
    assert routes.thesis_comment_moderate(out["id"], routes.ModerateIn(action="restore"), _s(engine, 1, "owner"))
    assert routes.thesis_comment_delete("PLTR", db) == {"deleted": True}
    with pytest.raises(HTTPException) as exc:
        routes.thesis_comment_create("NOPE", routes.CommentIn(body=GOOD), db)
    assert exc.value.status_code == 404


def test_comments_are_exported_and_purged_by_tenant_deletion(engine):
    from app.services import privacy_service as ps

    assert ("thesis_comments", ThesisComment) in ps.EXPORT_TABLES
    assert ("thesis_comment_reports", ThesisCommentReport) in ps.EXPORT_TABLES
    _setup(engine, holders=(1, 2))
    tc.create_comment(_s(engine, 1), "PLTR", GOOD)
    tc.create_comment(_s(engine, 2), "PLTR", GOOD)
    with engine.begin() as conn:
        tables = ps._tenant_scoped_tables(conn)
        names = [t.name for t in tables]
        assert names.index("thesis_comment_reports") < names.index("thesis_comments") < names.index("thesis_versions")
        t = next(t for t in tables if t.name == "thesis_comments")
        conn.execute(t.delete().where(t.c.tenant_id == 1))
    with Session(engine) as raw:
        assert raw.execute(text("select tenant_id from thesis_comments")).all() == [(2,)]


def test_owner_user_id_in_another_tenant_cannot_moderate(engine, monkeypatch):
    """El propietario es (tenant, usuario): el mismo user_id en un tenant ajeno no modera."""
    _setup(engine)
    cid = _comment(engine)
    for t in (2, 3, 4):
        tc.report_comment(_s(engine, t), cid, "spam")
    _owner(monkeypatch)
    _make_owner_tenant(engine)  # tenant 6 es el propietario; tenant 1 no
    impostor = _s(engine, 1, "owner")
    with pytest.raises(tc.CommentError) as exc:
        tc.review_queue(impostor)
    assert exc.value.status_code == 403
    with pytest.raises(tc.CommentError) as exc:
        tc.moderate(impostor, cid, "remove")
    assert exc.value.status_code == 403
    # Mismo tenant del propietario pero otro usuario: tampoco.
    with pytest.raises(tc.CommentError) as exc:
        tc.review_queue(_s(engine, 6, "otro"))
    assert exc.value.status_code == 403
    # Tenant sin fila (sesion huerfana): 403, no un 500.
    with pytest.raises(tc.CommentError) as exc:
        tc.review_queue(_s(engine, 999, "owner"))
    assert exc.value.status_code == 403
    # El propietario real (tenant 6, usuario owner) sigue pasando.
    assert tc.review_queue(_s(engine, 6, "owner"))["hidden"][0]["id"] == cid
def test_session_without_user_never_owns_a_comment_of_user_named_none(engine):
    """str(None) == "None": una sesion con tenant y sin usuario no es dueña de nada."""
    _setup(engine, holders=(1,))
    tc.create_comment(_s(engine, 1, "None"), "PLTR", GOOD)
    anon = _s(engine, 1)
    del anon.info["user_id"]
    out = tc.list_comments(anon, "PLTR")["comments"]
    assert [c["mine"] for c in out] == [False]
    owner = tc.list_comments(_s(engine, 1, "None"), "PLTR")["comments"]
    assert [c["mine"] for c in owner] == [True]


@pytest.mark.parametrize("body", [
    "Escribeme a inversor@example.com y te paso el analisis completo.",
    "Mi IBAN es ES91 2100 0418 4502 0005 1332 para la aportacion.",
    "Llamame al 612 345 678 y lo comentamos fuera de la plataforma.",
    "Esta posicion ofrece rentabilidad garantizada a un ano vista.",
    "Garantizo una ganancia si entras ahora en la empresa.",
])
def test_comment_rejects_personal_data_and_return_promises(body):
    with pytest.raises(tc.CommentError) as exc:
        tc.validate_body(body)
    assert exc.value.status_code == 422


@pytest.mark.parametrize("body", [
    GOOD,
    "La rentabilidad no esta garantizada: el riesgo de ejecucion es alto.",
    "El beneficio depende de que el margen se mantenga en 2027.",
])
def test_comment_allows_legitimate_risk_discussion(body):
    assert tc.validate_body(body) == body


def test_report_accepts_personal_data_and_promise_reasons(engine):
    _setup(engine)
    cid = tc.create_comment(_s(engine, 1), "PLTR", GOOD)["id"]
    assert tc.report_comment(_s(engine, 2), cid, "datos_personales") == {"reported": True}
    assert tc.report_comment(_s(engine, 3), cid, "promesa") == {"reported": True}


def test_delete_is_soft_recomment_revives_and_moderated_stays_blocked(engine):
    _setup(engine, holders=(1, 2))
    first = tc.create_comment(_s(engine, 1, username="autor"), "PLTR", GOOD)
    assert tc.delete_comment(_s(engine, 1, username="autor"), "PLTR") == {"deleted": True}
    assert tc.delete_comment(_s(engine, 1, username="autor"), "PLTR") == {"deleted": False}
    assert tc.list_comments(_s(engine, 2), "PLTR")["comments"] == []
    # Recomentar revive la misma fila: el ancla de seguimiento no se rompe.
    again = tc.create_comment(_s(engine, 1, username="autor"), "PLTR",
                              "Segunda opinion tras pensarlo mejor.")
    assert again["id"] == first["id"]
    # Oculto por moderacion: ni editar ni borrar+recomentar lo resucita.
    with Session(engine) as raw:
        raw.info["tenant_id"] = 1
        row = raw.get(ThesisComment, first["id"])
        row.status, row.hidden_reason = "hidden", "reports"
        raw.commit()
    with pytest.raises(tc.CommentError) as exc:
        tc.edit_comment(_s(engine, 1, username="autor"), "PLTR", "Texto nuevo valido.")
    assert exc.value.status_code == 409
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(_s(engine, 2), first["id"], "spam")
    assert exc.value.status_code == 404
    assert tc.delete_comment(_s(engine, 1, username="autor"), "PLTR") == {"deleted": True}
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(_s(engine, 1, username="autor"), "PLTR", "Otra opinion valida.")
    assert exc.value.status_code == 409


def test_edit_returns_only_current_likes_on_this_comment_including_a_real_zero(engine):
    from app.services import thesis_social

    _setup(engine)
    owner = _s(engine, 1)
    mine = tc.create_comment(owner, "PLTR", GOOD)
    other = tc.create_comment(_s(engine, 2), "PLTR", "Mi hipótesis de ingresos es más moderada.")
    thesis_social.toggle_comment_like(_s(engine, 3), other["id"])
    for voter, expected in ((2, 1), (3, 2), (3, 1), (2, 0)):
        thesis_social.toggle_comment_like(_s(engine, voter), mine["id"])
        response = routes.thesis_comment_edit("PLTR", routes.CommentIn(body=f"Revisión {expected}: {GOOD}"), owner)
        assert response["like_count"] == expected
        assert response["like_count_verified"] is True
        assert response["my_like"] is False
        assert "tenant_id" not in response and "user_id" not in response
        current = next(c for c in tc.list_comments(owner, "PLTR")["comments"] if c["mine"])
        assert response["like_count"] == current["like_count"]
