"""La semilla anonimizada no deja tickers, nombres ni términos personales, y conserva importes."""
from sqlalchemy import select

from app.models.entities import Company, Position
from tests.cerebro_seed import POSITIONS, seeded_session
from tests.cerebro_seed_anon import anon_dca_reader, anonymized_session, leaks, mapping


def test_real_seed_does_leak_so_the_check_is_not_vacuous():
    assert leaks(seeded_session())


def test_anonymized_seed_has_no_leaks():
    assert leaks(anonymized_session()) == []


def test_amounts_and_structure_are_unchanged():
    real, anon = seeded_session(), anonymized_session()
    key = lambda db: sorted(  # noqa: E731
        (float(p.quantity), float(p.average_cost), float(p.market_value or 0))
        for p in db.scalars(select(Position)).all()
    )
    assert key(real) == key(anon)
    assert len(real.scalars(select(Company)).all()) == len(anon.scalars(select(Company)).all())
    assert len(POSITIONS) == len([p for p in anon.scalars(select(Position)).all() if p.quantity > 0 and p.tenant_id == 1])


def test_tickers_are_fictitious_and_unique():
    tickers = [c.ticker for c in anonymized_session().scalars(select(Company)).all()]
    assert len(tickers) == len(set(tickers))
    assert all(t.startswith("ZA") for t in tickers)


def test_dca_reader_follows_the_mapping():
    table = mapping()
    out = anon_dca_reader(None, 1, {table["POOL"], "POOL"})
    assert set(out) == {table["POOL"]}
    assert out[table["POOL"]].symbol == table["POOL"]


def test_longest_name_wins_over_its_prefix():
    from tests.cerebro_seed_anon import _replace
    assert _replace("Foo Bar y Foo", {"Foo": "X", "Foo Bar": "Y"}) == "Y y X"


def test_personal_terms_are_mapped_and_removed():
    from tests.cerebro_seed_anon import EXTRA_TERMS
    assert all(t in mapping() for t in EXTRA_TERMS)
    assert "BlueBird" in mapping()
    assert leaks(anonymized_session()) == []
