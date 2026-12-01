"""Votos «me sirve»: solo versiones publicadas, un voto por usuario, agregados
sin identidades, holder calculado en servidor, aislamiento entre tenants."""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api.routes import thesis as routes
from app.models.entities import Base, Portfolio, Position, Tenant, ThesisVersion, ThesisVote
from app.services import thesis_votes as tv


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with eng.connect() as conn:
        conn.execute(text(
            "INSERT INTO companies (ticker, name, exchange, currency, sector, industry, company_type,"
            " valuation_model, special_sources, special_risks, factor_tags, created_at, updated_at)"
            " VALUES ('PLTR','Palantir','NASDAQ','USD','Tech','Software','operating','standard_dcf',"
            "'[]','[]','[]','2026-11-09 00:00:00','2026-11-09 00:00:00')"))
        conn.commit()
    with Session(eng) as db:
        db.add_all([Tenant(external_id="t1", name="t1"), Tenant(external_id="t2", name="t2")])
        db.commit()
    yield eng
    eng.dispose()


def _session(engine, tenant, user):
    db = Session(engine)
    db.info["tenant_id"], db.info["user_id"] = tenant, user
    return db


def _publish(engine, tenant=1, status="published", version=1):
    with Session(engine) as db:
        db.info["tenant_id"] = tenant
        row = ThesisVersion(company_id=1, version=version, status=status,
                            thesis_markdown="m", executive_summary="s")
        db.add(row)
        db.commit()
        return row.id


def _hold(engine, tenant, qty=10):
    db = _session(engine, tenant, "u")
    pf = Portfolio(name="Main")
    db.add(pf)
    db.flush()
    db.add(Position(portfolio_id=pf.id, company_id=1, quantity=qty))
    db.commit()
    db.close()


def test_vote_is_idempotent_and_counts_once(engine):
    vid = _publish(engine)
    db = _session(engine, 1, "a")
    first = tv.cast_vote(db, "PLTR")
    second = tv.cast_vote(db, "PLTR")
    assert first == second
    assert first["thesis_version_id"] == vid and first["vote_count"] == 1 and first["my_vote"] is True
    assert first["few_votes"] is True and first["holder_vote_count"] == 0


def test_holder_is_computed_from_own_open_position_only(engine):
    _publish(engine)
    _hold(engine, 1)
    _hold(engine, 2, qty=0)
    assert tv.cast_vote(_session(engine, 1, "a"), "PLTR")["holder_vote_count"] == 1
    out = tv.cast_vote(_session(engine, 2, "b"), "PLTR")
    assert out["vote_count"] == 2 and out["holder_vote_count"] == 1


@pytest.mark.parametrize("external_id,name", [("manual-demo-1", "x"), ("t3", "Cuenta Demo"), ("instinct-audit", "x")])
def test_demo_and_audit_tenants_never_count_as_holders(engine, external_id, name):
    _publish(engine)
    with Session(engine) as db:
        db.add(Tenant(external_id=external_id, name=name))
        db.commit()
        tid = db.scalar(text("select id from tenants where external_id = :e"), {"e": external_id})
    _hold(engine, tid)
    out = tv.cast_vote(_session(engine, tid, "a"), "PLTR")
    assert out["vote_count"] == 1 and out["holder_vote_count"] == 0


def test_holder_uses_the_voters_tenant_not_the_thesis_tenant(engine):
    _publish(engine, tenant=1)
    _hold(engine, 1)  # tenant de la tesis tiene posicion; el votante (tenant 2) no
    out = tv.cast_vote(_session(engine, 2, "b"), "PLTR")
    assert out["holder_vote_count"] == 0


def test_summary_has_no_identities_or_positions(engine):
    _publish(engine)
    _hold(engine, 1)
    out = tv.cast_vote(_session(engine, 1, "secret-user"), "PLTR")
    blob = repr(out)
    assert "secret-user" not in blob and "tenant" not in blob and "quantity" not in blob
    assert set(out) == {"thesis_version_id", "version", "vote_count", "holder_vote_count",
                        "my_vote", "few_votes", "label"}


def test_shared_published_thesis_is_votable_across_tenants_and_isolated_on_delete(engine):
    _publish(engine, tenant=1)
    a, b = _session(engine, 1, "a"), _session(engine, 2, "b")
    tv.cast_vote(a, "PLTR")
    out = tv.cast_vote(b, "PLTR")
    assert out["vote_count"] == 2
    after = tv.remove_vote(b, "PLTR")
    assert after["vote_count"] == 1 and after["my_vote"] is False
    assert tv.read_votes(a, "PLTR")["my_vote"] is True


def test_unpublished_or_missing_thesis_cannot_be_voted(engine):
    _publish(engine, status="draft")
    db = _session(engine, 1, "a")
    for call in (tv.cast_vote, tv.read_votes, tv.remove_vote):
        with pytest.raises(tv.VoteError) as exc:
            call(db, "PLTR")
        assert exc.value.status_code == 404
    with pytest.raises(tv.VoteError):
        tv.read_votes(db, "NOPE")


def test_anonymous_session_cannot_vote_but_can_read(engine):
    _publish(engine)
    anon = Session(engine)
    for call in (tv.cast_vote, tv.remove_vote):
        with pytest.raises(tv.VoteError) as exc:
            call(anon, "PLTR")
        assert exc.value.status_code == 401
    out = tv.read_votes(anon, "PLTR")
    assert out["my_vote"] is None and out["vote_count"] == 0


def test_enough_votes_clear_the_few_votes_warning(engine):
    _publish(engine)
    for i in range(tv.MIN_VOTES_FOR_SIGNAL):
        out = tv.cast_vote(_session(engine, 1, f"u{i}"), "PLTR")
    assert out["vote_count"] == 5 and out["few_votes"] is False


def test_vote_on_new_version_does_not_carry_over(engine):
    _publish(engine, version=1)
    db = _session(engine, 1, "a")
    tv.cast_vote(db, "PLTR")
    _publish(engine, version=2)
    out = tv.read_votes(db, "PLTR")
    assert out["version"] == 2 and out["vote_count"] == 0 and out["my_vote"] is False


def test_routes_map_vote_errors_to_http(engine):
    _publish(engine)
    ok = _session(engine, 1, "a")
    assert routes.thesis_vote_put("PLTR", ok)["vote_count"] == 1
    assert routes.thesis_votes_summary("PLTR", ok)["my_vote"] is True
    assert routes.thesis_vote_delete("PLTR", ok)["vote_count"] == 0
    with pytest.raises(HTTPException) as exc:
        routes.thesis_vote_put("NOPE", ok)
    assert exc.value.status_code == 404


def test_votes_are_part_of_the_privacy_export():
    from app.services import privacy_service

    assert ("thesis_votes", ThesisVote) in privacy_service.EXPORT_TABLES


def _second_company(engine):
    with engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO companies (ticker, name, exchange, currency, sector, industry, company_type,"
            " valuation_model, special_sources, special_risks, factor_tags, created_at, updated_at)"
            " VALUES ('MSFT','Microsoft','NASDAQ','USD','Tech','Software','operating','standard_dcf',"
            "'[]','[]','[]','2026-11-09 00:00:00','2026-11-09 00:00:00')"))
        conn.commit()


def test_position_in_another_company_does_not_make_a_holder(engine):
    _publish(engine)
    _second_company(engine)
    db = _session(engine, 1, "u")
    pf = Portfolio(name="Main")
    db.add(pf)
    db.flush()
    db.add(Position(portfolio_id=pf.id, company_id=2, quantity=10))
    db.commit()
    db.close()
    assert tv.cast_vote(_session(engine, 1, "a"), "PLTR")["holder_vote_count"] == 0


def test_same_user_id_in_two_tenants_votes_and_removes_independently(engine):
    _publish(engine)
    a, b = _session(engine, 1, "same"), _session(engine, 2, "same")
    tv.cast_vote(b, "PLTR")  # el tenant 2 vota primero: su fila es la primera con ese user_id
    assert tv.read_votes(a, "PLTR")["my_vote"] is False
    tv.cast_vote(a, "PLTR")
    assert tv.read_votes(a, "PLTR")["vote_count"] == 2
    tv.remove_vote(a, "PLTR")
    assert tv.read_votes(a, "PLTR")["my_vote"] is False
    assert tv.read_votes(b, "PLTR")["my_vote"] is True
    with Session(engine) as raw:
        rows = raw.execute(text("select tenant_id, user_id from thesis_votes")).all()
    assert rows == [(2, "same")]


@pytest.mark.parametrize("user", ["", None])
def test_empty_user_id_is_unauthorized(engine, user):
    _publish(engine)
    db = _session(engine, 1, user)
    for call in (tv.cast_vote, tv.remove_vote):
        with pytest.raises(tv.VoteError) as exc:
            call(db, "PLTR")
        assert exc.value.status_code == 401
    assert tv.read_votes(db, "PLTR")["my_vote"] is None


def test_own_published_thesis_wins_over_shared_one(engine):
    shared = _publish(engine, tenant=1, version=3)
    own = _publish(engine, tenant=2, version=1)
    out = tv.cast_vote(_session(engine, 2, "b"), "PLTR")
    assert out["thesis_version_id"] == own != shared
    other = tv.read_votes(_session(engine, 1, "a"), "PLTR")
    assert other["thesis_version_id"] == shared and other["vote_count"] == 0


def test_concurrent_put_is_idempotent_not_a_500(engine, monkeypatch):
    _publish(engine)
    real = tv._holds_position

    def racing(db, company_id):
        # Otro PUT del mismo usuario se confirma entre el chequeo y el INSERT.
        rival = _session(engine, 1, "a")
        rival.add(ThesisVote(thesis_version_id=1, company_id=1, user_id="a", holds_position=False))
        rival.commit()
        rival.close()
        return real(db, company_id)

    monkeypatch.setattr(tv, "_holds_position", racing)
    out = tv.cast_vote(_session(engine, 1, "a"), "PLTR")
    assert out["vote_count"] == 1 and out["my_vote"] is True


def test_account_deletion_purges_votes_of_that_tenant_only(engine):
    from app.services import privacy_service as ps

    _publish(engine)
    tv.cast_vote(_session(engine, 1, "a"), "PLTR")
    tv.cast_vote(_session(engine, 2, "b"), "PLTR")
    with engine.begin() as conn:
        tables = ps._tenant_scoped_tables(conn)
        names = [t.name for t in tables]
        assert "thesis_votes" in names
        assert names.index("thesis_votes") < names.index("thesis_versions")
        votes = next(t for t in tables if t.name == "thesis_votes")
        conn.execute(votes.delete().where(votes.c.tenant_id == 1))
    with Session(engine) as raw:
        assert raw.execute(text("select tenant_id from thesis_votes")).all() == [(2,)]


def test_my_vote_ignores_other_users_of_the_same_tenant(engine):
    _publish(engine)
    tv.cast_vote(_session(engine, 1, "alice"), "PLTR")
    bob = _session(engine, 1, "bob")
    assert tv.read_votes(bob, "PLTR")["my_vote"] is False
    assert tv.read_votes(bob, "PLTR")["vote_count"] == 1
    # bob quitando su (inexistente) voto no borra el de alice
    assert tv.remove_vote(bob, "PLTR")["vote_count"] == 1
    assert tv.read_votes(_session(engine, 1, "alice"), "PLTR")["my_vote"] is True
