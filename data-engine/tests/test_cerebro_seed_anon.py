"""La semilla anonimizada no deja tickers, nombres ni términos personales, y conserva importes."""
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.entities import Company, Position
from tests.cerebro_seed import POSITIONS, seeded_session
from tests.cerebro_seed_anon import anon_dca_reader, anonymized_session, leaks, mapping


def test_real_seed_does_leak_so_the_check_is_not_vacuous():
    assert leaks(seeded_session())


def test_anonymized_seed_has_no_leaks():
    assert leaks(anonymized_session()) == []


def test_structure_is_kept_but_amounts_are_synthetic():
    real, anon = seeded_session(), anonymized_session()
    assert len(real.scalars(select(Company)).all()) == len(anon.scalars(select(Company)).all())
    open_real = [p for p in real.scalars(select(Position)).all() if p.quantity > 0]
    open_anon = [p for p in anon.scalars(select(Position)).all() if p.quantity > 0]
    assert len(open_real) == len(open_anon) == len(POSITIONS)
    originals = {float(p.market_value_base) for p in open_real}
    assert not originals & {float(p.market_value_base) for p in open_anon}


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


def test_no_original_amount_survives_and_real_seed_does_surviving():
    from tests.cerebro_seed_anon import surviving_amounts
    assert surviving_amounts(seeded_session(), seeded_session())  # no vacuo: la semilla real se detecta
    assert surviving_amounts(seeded_session(), anonymized_session()) == []


def test_weights_and_values_differ_per_position():
    from sqlalchemy import select

    from app.models.entities import Position

    def weights(db):
        rows = [p for p in db.scalars(select(Position)).all() if p.tenant_id == 1 and p.quantity > 0]
        total = sum(float(p.market_value_base) for p in rows)
        return {p.company_id: round(float(p.market_value_base) / total * 100, 1) for p in rows}

    real, anon = weights(seeded_session()), weights(anonymized_session())
    assert real.keys() == anon.keys()
    assert all(real[k] != anon[k] for k in real)


def test_unknown_numeric_column_fails_closed(monkeypatch):
    from tests import cerebro_seed_anon as m
    monkeypatch.setattr(m, "PRICE_COLS", m.PRICE_COLS - {"close"})
    monkeypatch.setattr(m, "MONEY_COLS", m.MONEY_COLS - {"close"})
    with pytest.raises(RuntimeError):
        m.anonymized_session()


def test_factor_never_leaves_amount_unchanged():
    from tests.cerebro_seed_anon import _factor
    assert all(abs(_factor(c, s) - 1) >= Decimal("0.1") for c in range(1, 200) for s in (7, 11))


def test_price_and_quantity_factors_are_independent():
    from tests.cerebro_seed_anon import _factor
    assert any(_factor(c, 7) != _factor(c, 11) for c in range(1, 20))


def test_quantity_and_price_are_scaled_independently_in_the_session():
    from sqlalchemy import select

    from app.models.entities import Position
    real = {p.id: p for p in seeded_session().scalars(select(Position)).all() if p.quantity > 0}
    anon = {p.id: p for p in anonymized_session().scalars(select(Position)).all() if p.quantity > 0}
    ratios = [(float(anon[i].quantity / real[i].quantity), float(anon[i].market_price / real[i].market_price))
              for i in real]
    assert any(abs(q - p) > 0.01 for q, p in ratios)


def test_every_numeric_column_in_the_metadata_is_classified():
    from tests.cerebro_seed_anon import unclassified_columns
    assert unclassified_columns() == []


def test_json_numbers_are_transformed_and_weights_keep_their_total():
    from sqlalchemy import select

    from app.models.entities import AlertRule, InvestmentPlan
    real, anon = seeded_session(), anonymized_session()
    rw = [a["weight"] for a in real.scalars(select(InvestmentPlan)).first().target_allocations]
    aw = [a["weight"] for a in anon.scalars(select(InvestmentPlan)).first().target_allocations]
    assert rw == [50, 50] and aw != rw and abs(sum(aw) - sum(rw)) < 0.11
    assert real.scalars(select(AlertRule)).first().condition["price"] != anon.scalars(select(AlertRule)).first().condition["price"]


def test_json_number_without_rule_fails_closed():
    from tests.cerebro_seed_anon import _scale_json
    with pytest.raises(RuntimeError):
        _scale_json({"unknown_metric": 3}, 1, "t.c")


def test_surviving_amounts_sees_json_numbers(monkeypatch):
    from tests import cerebro_seed_anon as m
    real = seeded_session()
    monkeypatch.setattr(m, "_scale_json", lambda v, cid, where: v)
    found = m.surviving_amounts(real, m.anonymized_session())
    assert any("target_allocations" in f for f in found) and any("condition" in f for f in found)


@pytest.mark.parametrize("items", [
    [{"weight": 0}], [{"weight": 0}, {"weight": 0}], [{"weight": 0, "x": "a"}], [{"weight": -5}, {"weight": 5}], [{"weight": -5}, {"weight": 20}],
])
def test_weights_without_positive_total_do_not_crash_and_stay_as_they_are(items):
    import copy

    from tests.cerebro_seed_anon import _scale_weights
    before = copy.deepcopy(items)
    _scale_weights(items)
    assert items == before


def test_weights_with_positive_total_still_change_and_keep_total():
    from tests.cerebro_seed_anon import _scale_weights
    items = [{"weight": 70}, {"weight": 30}]
    _scale_weights(items)
    assert [i["weight"] for i in items] != [70, 30]
    assert abs(sum(i["weight"] for i in items) - 100) < 0.11


def test_invalidation_text_percentages_are_a_declared_limit():
    """Los % del texto de invalidación se conservan a propósito (umbrales de la empresa)."""
    from sqlalchemy import select

    from app.models.entities import ThesisVersion
    texts = " ".join(str(t.invalidation_criteria) for t in anonymized_session().scalars(select(ThesisVersion)).all())
    assert "60 %" in texts and "28 %" in texts


def test_new_columns_land_in_their_exact_bucket():
    """Pin del mutante del auditor: no basta con que cada columna este en ALGUN
    bucket («usd» de VALUE a KEEP sobrevivia): cada una va en el suyo."""
    from tests.cerebro_seed_anon import _kind

    esperado = {
        ("strategy_lab_verdicts", "sr_periodo"): "keep",
        ("strategy_lab_verdicts", "sr0_periodo"): "keep",
        ("strategy_lab_verdicts", "dsr"): "keep",
        ("cripto_velas", "apertura"): "price",
        ("cripto_velas", "maximo"): "price",
        ("cripto_velas", "minimo"): "price",
        ("cripto_velas", "cierre"): "price",
        ("cripto_velas", "volumen"): "keep",
        ("cripto_oi_snapshots", "contratos"): "qty",
        ("cripto_oi_snapshots", "usd"): "value",
        ("cripto_funding", "tasa"): "keep",
        ("cripto_funding", "proxima_tasa"): "keep",
        ("crypto_signals", "valor"): "keep",
        ("crypto_signals", "umbral"): "keep",
        ("crypto_paper_trades", "entrada_precio"): "price",
        ("crypto_paper_trades", "salida_precio"): "price",
        ("crypto_paper_trades", "fee_entrada"): "value",
        ("crypto_paper_trades", "fee_salida"): "value",
        ("crypto_paper_trades", "pnl_pct_neto"): "keep",
        ("crypto_paper_trades", "cantidad"): "qty",
    }
    for (tabla, columna), kind in esperado.items():
        assert _kind(tabla, columna) == kind, f"{tabla}.{columna}"
