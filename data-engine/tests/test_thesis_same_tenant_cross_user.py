"""Dos usuarios del MISMO tenant no se pisan en votos, comentarios, follows y reportes.

El aislamiento por tenant ya lo cubre el hook ORM y test_same_user_id_in_two_tenants.
Estas consultas pasan include_all_tenants=True y filtran a mano por (tenant, user):
quitar el filtro de user_id dejaria ver/borrar/contar filas del compañero de tenant
sin que ningun test existente se enterase. Cada test fija un filtro concreto.
"""

import pytest
from sqlalchemy import text

from app.services import thesis_comments as tc
from app.services import thesis_votes as tv
from tests.test_thesis_follows import (  # noqa: F401  (fixture engine incluido)
    GOOD,
    _comment,
    _hold,
    _publish,
    _s,
    engine,
)


def _count(db, table):
    return db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()  # noqa: S608


def _hold_also(engine, tenant, company):
    """Posicion en otra empresa dentro de la cartera ya creada por _hold."""
    from app.models.entities import Portfolio, Position

    db = _s(engine, tenant)
    pf = db.query(Portfolio).one()
    db.add(Position(portfolio_id=pf.id, company_id=company, quantity=10))
    db.commit()
    db.close()


def _setup(engine):
    _publish(engine)
    _hold(engine, 1)
    _hold(engine, 2)


def test_votes_are_per_user_inside_a_tenant(engine):
    _setup(engine)
    a, b = _s(engine, 1, "a"), _s(engine, 1, "b")
    tv.cast_vote(a, "PLTR")
    assert tv.read_votes(b, "PLTR")["my_vote"] is False  # filtro user_id de summary
    tv.cast_vote(b, "PLTR")  # filtro user_id de cast_vote: no es 'ya votaste'
    assert _count(a, "thesis_votes") == 2
    tv.remove_vote(b, "PLTR")  # filtro user_id de remove_vote: no borra el de a
    assert _count(a, "thesis_votes") == 1
    assert tv.read_votes(a, "PLTR")["my_vote"] is True


def test_comment_ops_only_touch_own_row_inside_a_tenant(engine):
    _setup(engine)
    _comment(engine, 1, "a", "autor_a")
    b = _s(engine, 1, "b", "autor_b")
    assert [c["mine"] for c in tc.list_comments(b, "PLTR")["comments"]] == [False]
    with pytest.raises(tc.CommentError) as exc:  # _own filtra por user_id
        tc.edit_comment(b, "PLTR", GOOD)
    assert exc.value.status_code == 404
    assert tc.delete_comment(b, "PLTR") == {"deleted": False}
    assert _count(b, "thesis_comments") == 1
    tc.create_comment(b, "PLTR", GOOD)  # no choca con el comentario de a (409)
    assert _count(b, "thesis_comments") == 2


def test_daily_comment_cap_is_per_user_not_per_tenant(engine, monkeypatch):
    _setup(engine)
    _publish(engine, company=2)
    _hold_also(engine, 1, 2)
    monkeypatch.setattr(tc, "MAX_NEW_COMMENTS_PER_DAY", 1)
    _comment(engine, 1, "a", "autor_a")
    b = _s(engine, 1, "b", "autor_b")
    assert tc.create_comment(b, "MSFT", GOOD)["mine"] is True  # el cupo de a no cuenta
    with pytest.raises(tc.CommentError) as exc:
        tc.create_comment(_s(engine, 1, "a", "autor_a"), "MSFT", GOOD)
    assert exc.value.status_code == 429


def test_follows_are_per_user_inside_a_tenant(engine, monkeypatch):
    _setup(engine)
    cid = _comment(engine, 2, "x", "autor_x")
    monkeypatch.setattr(tc, "MAX_ACTIVE_FOLLOWS", 1)
    monkeypatch.setattr(tc, "MAX_NEW_FOLLOWS_PER_DAY", 1)
    a, b = _s(engine, 1, "a"), _s(engine, 1, "b")
    tc.follow_comment_author(a, cid)
    assert [c["followed"] for c in tc.list_comments(b, "PLTR")["comments"]] == [False]  # pares por user
    assert (
        tc.follow_comment_author(b, cid)["followed"] is True
    )  # follow existente, cupos activo y diario por user
    assert _count(a, "thesis_investor_follows") == 2
    tc.unfollow_comment_author(b, cid)  # el unfollow de b no borra el de a
    assert _count(a, "thesis_investor_follows") == 1
    assert [c["followed"] for c in tc.list_comments(a, "PLTR")["comments"]] == [True]


def test_report_daily_cap_is_per_user_inside_a_tenant(engine, monkeypatch):
    _setup(engine)
    c1 = _comment(engine, 1, "a", "autor_a")
    _publish(engine, company=2)
    _hold_also(engine, 1, 2)
    c2 = _comment(engine, 1, "a2", "autor_a2", company=2)
    monkeypatch.setattr(tc, "MAX_REPORTS_PER_DAY", 1)
    x, y = _s(engine, 2, "x"), _s(engine, 2, "y")
    tc.report_comment(x, c1, "spam")
    with pytest.raises(tc.CommentError) as exc:
        tc.report_comment(x, c2, "spam")
    assert exc.value.status_code == 429
    assert tc.report_comment(y, c2, "spam") == {"reported": True}  # el cupo de x no cuenta para y


def test_unfollow_only_drops_the_followed_author_not_their_tenant_mates(engine):
    _setup(engine)
    cx = _comment(engine, 2, "x", "autor_x")
    cy = _comment(engine, 2, "y", "autor_y")
    b = _s(engine, 1, "b")
    tc.follow_comment_author(b, cx)
    tc.follow_comment_author(b, cy)
    assert _count(b, "thesis_investor_follows") == 2
    tc.unfollow_comment_author(b, cx)  # filtro followed_user_id: y sigue seguido
    rows = b.execute(text("SELECT followed_user_id FROM thesis_investor_follows")).all()
    assert rows == [("y",)]
