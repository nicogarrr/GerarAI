"""Seguir inversores (fase 3): follow anclado al comentario, identidad del
autor resuelta en backend, idempotente, topes 50 activos / 20 altas al dia,
marcado y orden seguidos-primero en el listado, sin contadores."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session

from app.api.routes import thesis as routes
from app.models.entities import (
    Base, Portfolio, Position, Tenant, ThesisComment, ThesisInvestorFollow, ThesisVersion,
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
        db.commit()
    yield eng
    eng.dispose()


def _s(engine, tenant, user="u", username="inversor_1"):
    db = Session(engine)
    db.info["tenant_id"], db.info["user_id"] = tenant, user
    if username is not None:
        db.info["username"] = username
    return db


def _publish(engine, tenant=1, company=1, version=1):
    with Session(engine) as db:
        db.info["tenant_id"] = tenant
        row = ThesisVersion(company_id=company, version=version, status="published",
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


def _comment(engine, tenant, user, username, body=GOOD, company=1):
    """Comenta como (tenant, user) y devuelve el id del comentario."""
    db = _s(engine, tenant, user, username)
    out = tc.create_comment(db, "PLTR" if company == 1 else "MSFT", body)
    db.close()
    return out["id"]


def _setup3(engine):
    """Tesis publicada y tres autores (tenants 1, 2, 3) con comentario."""
    _publish(engine)
    ids = []
    for t in (1, 2, 3):
        _hold(engine, t)
        ids.append(_comment(engine, t, "u", f"autor_{t}"))
    return ids


def test_follow_marks_and_orders_followed_first(engine):
    ids = _setup3(engine)
    follower = _s(engine, 4, "f")
    assert tc.follow_comment_author(follower, ids[1]) == {"followed": True, "author": "autor_2"}
    out = tc.list_comments(follower, "PLTR")
    follower.close()
    authors = [c["author"] for c in out["comments"]]
    assert authors[0] == "autor_2"
    assert [c["followed"] for c in out["comments"]] == [True, False, False]
    assert authors[1:] == ["autor_1", "autor_3"]  # cronologico dentro del grupo


def test_follow_is_idempotent_and_race_safe(engine, monkeypatch):
    ids = _setup3(engine)
    db = _s(engine, 4, "f")
    assert tc.follow_comment_author(db, ids[0])["followed"] is True
    assert tc.follow_comment_author(db, ids[0])["followed"] is True
    rows = db.execute(text("SELECT COUNT(*) FROM thesis_investor_follows")).scalar()
    assert rows == 1
    # Carrera: el chequeo previo no ve la fila pero la unique la tiene.
    monkeypatch.setattr(tc, "_existing_follow", lambda *a: None)
    assert tc.follow_comment_author(db, ids[0])["followed"] is True
    assert db.execute(text("SELECT COUNT(*) FROM thesis_investor_follows")).scalar() == 1
    db.close()


def test_follow_requires_signed_identity(engine):
    ids = _setup3(engine)
    for user in ("", None):
        with pytest.raises(tc.CommentError) as exc:
            tc.follow_comment_author(_s(engine, 4, user), ids[0])
        assert exc.value.status_code == 401
        with pytest.raises(tc.CommentError) as exc:
            tc.unfollow_comment_author(_s(engine, 4, user), ids[0])
        assert exc.value.status_code == 401


def test_follow_unknown_or_removed_comment_is_404(engine):
    ids = _setup3(engine)
    db = _s(engine, 4, "f")
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, 9999)
    assert exc.value.status_code == 404
    with Session(engine) as w:
        w.execute(text("UPDATE thesis_comments SET status='removed' WHERE id=:i"), {"i": ids[0]})
        w.commit()
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, ids[0])
    assert exc.value.status_code == 404
    db.close()


def test_cannot_follow_pseudonym_author_or_yourself(engine):
    _publish(engine)
    _hold(engine, 1)
    # Comentario antiguo con seudonimo (author_username NULL, anterior a la
    # fase 3): hoy crear ya exige nombre, asi que se simula el dato legado.
    anon_id = _comment(engine, 1, "u", "autor_u")
    with Session(engine) as w:
        w.execute(text("UPDATE thesis_comments SET author_username=NULL WHERE id=:i"), {"i": anon_id})
        w.commit()
    named_id = _comment(engine, 1, "v", "autor_v", body="Otra tesis razonable sobre el margen.")
    db = _s(engine, 4, "f")
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, anon_id)
    assert exc.value.status_code == 422
    me = _s(engine, 1, "v")
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(me, named_id)
    assert exc.value.status_code == 422
    db.close()
    me.close()


def test_follow_response_never_leaks_tenant_or_user_identity(engine):
    ids = _setup3(engine)
    db = _s(engine, 4, "f")
    out = tc.follow_comment_author(db, ids[0])
    db.close()
    assert set(out) == {"followed", "author"}
    assert out["author"] == "autor_1"


def test_active_follows_cap_and_real_constant(engine, monkeypatch):
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 1)
    db = _s(engine, 4, "f")
    assert tc.follow_comment_author(db, ids[0])["followed"] is True
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, ids[1])
    assert exc.value.status_code == 429
    db.close()
    monkeypatch.undo()
    assert tc.MAX_ACTIVE_FOLLOWS == 50


def test_daily_new_follows_cap_and_real_constant(engine, monkeypatch):
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 99)
    monkeypatch.setattr(tc, "MAX_NEW_FOLLOWS_PER_DAY", 2)
    db = _s(engine, 4, "f")
    assert tc.follow_comment_author(db, ids[0])["followed"] is True
    assert tc.follow_comment_author(db, ids[1])["followed"] is True
    # Re-seguir un par existente no consume cupo del dia (idempotente).
    assert tc.follow_comment_author(db, ids[0])["followed"] is True
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, ids[2])
    assert exc.value.status_code == 429
    db.close()
    monkeypatch.undo()
    assert tc.MAX_NEW_FOLLOWS_PER_DAY == 20


def test_unfollow_removes_mark_and_is_idempotent(engine):
    ids = _setup3(engine)
    db = _s(engine, 4, "f")
    tc.follow_comment_author(db, ids[0])
    assert tc.unfollow_comment_author(db, ids[0]) == {"followed": False}
    assert db.execute(text("SELECT COUNT(*) FROM thesis_investor_follows")).scalar() == 0
    out = tc.list_comments(db, "PLTR")
    assert [c["followed"] for c in out["comments"]] == [False, False, False]
    # Repetir no falla aunque no haya fila.
    assert tc.unfollow_comment_author(db, ids[0]) == {"followed": False}
    db.close()


def test_follow_survives_author_rename_identity_keyed(engine):
    _publish(engine)
    _hold(engine, 1)
    first = _comment(engine, 1, "u", "nombre_viejo")
    db = _s(engine, 4, "f")
    tc.follow_comment_author(db, first)
    # El autor cambia de nombre y comenta la version 2: el follow es por
    # identidad (tenant, usuario), no por el nombre congelado.
    _publish(engine, version=2)
    second = _comment(engine, 1, "u", "nombre_nuevo")
    out_v1 = tc.list_comments(db, "PLTR")
    db.close()
    assert [c["followed"] for c in out_v1["comments"]] == [True]
    assert out_v1["comments"][0]["author"] == "nombre_nuevo"
    assert second != first


def test_anonymous_list_marks_nothing_and_needs_no_follow_query(engine):
    _setup3(engine)
    anon = Session(engine)
    out = tc.list_comments(anon, "PLTR")
    assert [c["followed"] for c in out["comments"]] == [False, False, False]
    anon.close()


def test_routes_map_follow_and_unfollow_errors(engine):
    ids = _setup3(engine)
    db = _s(engine, 4, "f")
    assert routes.thesis_comment_follow(ids[0], db)["followed"] is True
    assert routes.thesis_comment_unfollow(ids[0], db) == {"followed": False}
    with pytest.raises(HTTPException) as exc:
        routes.thesis_comment_follow(9999, db)
    assert exc.value.status_code == 404
    db.close()


def test_list_issues_one_follow_query_and_none_when_anonymous(engine):
    ids = _setup3(engine)
    db = _s(engine, 4, "f")
    tc.follow_comment_author(db, ids[0])
    db.close()
    counts = {"n": 0}

    @event.listens_for(engine, "before_cursor_execute")
    def _count(conn, cursor, statement, parameters, context, executemany):
        if "thesis_investor_follow" in statement:
            counts["n"] += 1

    try:
        tc.list_comments(_s(engine, 4, "f"), "PLTR")
        assert counts["n"] == 1  # una sola consulta de follows con N comentarios
        counts["n"] = 0
        tc.list_comments(Session(engine), "PLTR")  # anonimo: ni la consulta
        assert counts["n"] == 0
    finally:
        event.remove(engine, "before_cursor_execute", _count)


def test_follow_hidden_comment_is_404_and_leaks_nothing(engine):
    ids = _setup3(engine)
    with Session(engine) as w:
        w.execute(text("UPDATE thesis_comments SET status='hidden' WHERE id=:i"), {"i": ids[0]})
        w.commit()
    db = _s(engine, 4, "f")
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, ids[0])
    assert exc.value.status_code == 404
    assert "autor_1" not in str(exc.value.detail)
    db.close()
    # El propio autor, que si ve su oculto en el listado, no puede seguirse: 422.
    mine = _s(engine, 1, "u")
    with pytest.raises(tc.CommentError) as exc2:
        tc.follow_comment_author(mine, ids[0])
    assert exc2.value.status_code == 422
    mine.close()


def test_unfollow_allowed_on_removed_comment_and_frees_slot(engine, monkeypatch):
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 1)
    db = _s(engine, 4, "f")
    tc.follow_comment_author(db, ids[0])
    with Session(engine) as w:
        w.execute(text("UPDATE thesis_comments SET status='removed' WHERE id=:i"), {"i": ids[0]})
        w.commit()
    assert tc.unfollow_comment_author(db, ids[0]) == {"followed": False}
    assert db.execute(text("SELECT COUNT(*) FROM thesis_investor_follows")).scalar() == 0
    assert tc.follow_comment_author(db, ids[1])["followed"] is True  # hueco liberado
    db.close()


def test_daily_cap_counts_altas_even_after_unfollow_cycles(engine, monkeypatch):
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 99)
    monkeypatch.setattr(tc, "MAX_NEW_FOLLOWS_PER_DAY", 2)
    db = _s(engine, 4, "f")
    tc.follow_comment_author(db, ids[0])
    tc.unfollow_comment_author(db, ids[0])
    tc.follow_comment_author(db, ids[0])  # segunda alta del mismo par: cuenta
    tc.unfollow_comment_author(db, ids[0])
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, ids[0])
    assert exc.value.status_code == 429
    db.close()


def test_daily_window_ignores_altas_older_than_a_day(engine, monkeypatch):
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_NEW_FOLLOWS_PER_DAY", 1)
    db = _s(engine, 4, "f")
    tc.follow_comment_author(db, ids[0])
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(db, ids[1])
    assert exc.value.status_code == 429
    old = datetime.now(UTC) - timedelta(hours=25)
    db.execute(text("UPDATE thesis_investor_follow_events SET created_at=:old"), {"old": old})
    db.commit()
    assert tc.follow_comment_author(db, ids[1])["followed"] is True
    db.close()


def test_two_authors_of_same_tenant_are_both_followable(engine):
    _publish(engine)
    _hold(engine, 1)
    c1 = _comment(engine, 1, "a", "autor_a")
    c2 = _comment(engine, 1, "b", "autor_b", body="Otro comentario razonable sobre la tesis.")
    db = _s(engine, 4, "f")
    assert tc.follow_comment_author(db, c1)["followed"] is True
    assert tc.follow_comment_author(db, c2)["followed"] is True
    assert db.execute(text("SELECT COUNT(*) FROM thesis_investor_follows")).scalar() == 2
    db.close()


def test_same_user_id_in_two_tenants_stays_isolated(engine, monkeypatch):
    # Mismo user_id "u" en dos tenants siguiendo AL MISMO autor: cada filtro por
    # tenant (pares del listado, follow existente, cupo de activos, borrado)
    # es lo unico que los separa.
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 1)
    a = _s(engine, 4, "u")
    tc.follow_comment_author(a, ids[0])
    b = _s(engine, 5, "u")
    out = tc.list_comments(b, "PLTR")
    assert [c["followed"] for c in out["comments"]] == [False, False, False]
    # Su cupo de activos es el suyo: con 1 follow ajeno, b aun no toca el tope.
    assert tc.follow_comment_author(b, ids[0])["followed"] is True
    assert b.execute(text("SELECT COUNT(*) FROM thesis_investor_follows")).scalar() == 2
    # El unfollow de b no borra la fila de a.
    assert tc.unfollow_comment_author(b, ids[0]) == {"followed": False}
    assert b.execute(text("SELECT COUNT(*) FROM thesis_investor_follows")).scalar() == 1
    out_a = tc.list_comments(a, "PLTR")
    assert [c["followed"] for c in out_a["comments"]] == [True, False, False]
    a.close()
    b.close()


def test_unfollow_is_always_200_even_for_unknown_id(engine):
    _setup3(engine)
    db = _s(engine, 4, "f")
    # Sin oraculo de IDs: id inexistente responde igual que uno sin follow.
    assert tc.unfollow_comment_author(db, 9999) == {"followed": False}
    assert tc.unfollow_comment_author(db, 9999) == {"followed": False}
    db.close()


def test_daily_cap_same_user_id_in_two_tenants_stays_isolated(engine, monkeypatch):
    # Quitar tenant_id del conteo de altas diarias hace fallar este test:
    # el cupo de "u" en el tenant 4 no puede gastar el de "u" en el tenant 5.
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 99)
    monkeypatch.setattr(tc, "MAX_NEW_FOLLOWS_PER_DAY", 1)
    a = _s(engine, 4, "u")
    tc.follow_comment_author(a, ids[0])
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(a, ids[1])
    assert exc.value.status_code == 429
    b = _s(engine, 5, "u")
    assert tc.follow_comment_author(b, ids[1])["followed"] is True
    a.close()
    b.close()


def test_follow_events_store_no_followed_identity():
    # Privacidad: la tabla de altas no registra a quien se siguio.
    from app.models.entities import ThesisInvestorFollowEvent

    cols = {c.name for c in ThesisInvestorFollowEvent.__table__.columns}
    assert "followed_tenant_id" not in cols
    assert "followed_user_id" not in cols
    assert {"id", "tenant_id", "user_id", "created_at", "updated_at"} <= cols


def test_daily_cap_is_per_user_within_same_tenant(engine, monkeypatch):
    # Mismo tenant, dos usuarios: el cupo diario de uno no gasta el del otro.
    # Quitar user_id== del conteo de altas diarias hace fallar este test.
    ids = _setup3(engine)
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 99)
    monkeypatch.setattr(tc, "MAX_NEW_FOLLOWS_PER_DAY", 1)
    a = _s(engine, 4, "gasta_cupo")
    tc.follow_comment_author(a, ids[0])
    with pytest.raises(tc.CommentError) as exc:
        tc.follow_comment_author(a, ids[1])
    assert exc.value.status_code == 429
    b = _s(engine, 4, "otro_usuario")
    assert tc.follow_comment_author(b, ids[1])["followed"] is True
    a.close()
    b.close()


def test_unfollow_one_of_two_authors_from_same_followed_tenant(engine):
    # Sigo a dos autores del MISMO tenant seguido: dejar de seguir a uno no
    # borra el otro follow (quitar followed_user_id== del delete lo borraria).
    _publish(engine)
    _hold(engine, 1)
    c1 = _comment(engine, 1, "a", "autor_a")
    c2 = _comment(engine, 1, "b", "autor_b", body="Otro comentario razonable sobre la tesis.")
    db = _s(engine, 4, "f")
    tc.follow_comment_author(db, c1)
    tc.follow_comment_author(db, c2)
    assert tc.unfollow_comment_author(db, c1) == {"followed": False}
    rows = db.execute(text("SELECT followed_user_id FROM thesis_investor_follows")).scalars().all()
    assert rows == ["b"]
    out = tc.list_comments(db, "PLTR")
    marked = {c["author"]: c["followed"] for c in out["comments"]}
    assert marked == {"autor_a": False, "autor_b": True}
    db.close()
