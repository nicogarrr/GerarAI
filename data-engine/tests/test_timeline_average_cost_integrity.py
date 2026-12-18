"""The chart cannot average costs in different currencies as one price."""
from datetime import date
from types import SimpleNamespace

import pytest

from app.services import company_events_service as svc


class DB:
    info = {'tenant_id': 'test'}

    def __init__(self, positions):
        self.positions = positions

    def scalars(self, query):
        return SimpleNamespace(all=lambda: self.positions)


def position(qty=10, cost=100, currency='USD'):
    return SimpleNamespace(quantity=qty, average_cost=cost, currency=currency)


@pytest.mark.parametrize('positions', [
    [position(), position(currency='EUR')],
    [position(currency='EUR')], [position(currency=None)],
    [position(), position(cost=None)], [position(), position(cost=float('nan'))],
    [position(), position(cost=0)], [position(), position(qty=float('nan'))],
])
def test_incomparable_or_incomplete_cost_is_unknown_but_start_is_retained(monkeypatch, positions):
    monkeypatch.setattr(svc, 'current_holding_starts', lambda *args: {1: date(2024, 1, 2)})
    result = svc.stored_holding(DB(positions), SimpleNamespace(id=1, currency='USD'))
    assert result['average_cost'] is None
    assert result['first_buy_date'] == '2024-01-02'
    assert result['notice']


def test_minor_currency_units_are_not_silently_treated_as_major(monkeypatch):
    monkeypatch.setattr(svc, 'current_holding_starts', lambda *args: {})
    result = svc.stored_holding(DB([position(currency='GBp')]), SimpleNamespace(id=1, currency='GBP'))
    assert result['average_cost'] is None
    assert result['notice']


def test_same_known_currency_still_computes_weighted_cost(monkeypatch):
    monkeypatch.setattr(svc, 'current_holding_starts', lambda *args: {})
    result = svc.stored_holding(DB([position(), position(qty=30, cost=120, currency='usd')]),
                                SimpleNamespace(id=1, currency='USD'))
    assert result == {'average_cost': 115, 'first_buy_date': None}


def ibkr_position(pid=1, qty=10, cost=100, currency='USD'):
    return SimpleNamespace(id=pid, quantity=qty, average_cost=cost,
                           currency=currency, source='ibkr_flex')


def _patch_reviews(monkeypatch, reviews):
    monkeypatch.setattr(svc, 'current_holding_starts', lambda *args: {})
    monkeypatch.setattr(
        'app.services.ibkr_cost_reconciliation.reconcile_ibkr_costs',
        lambda db, positions: reviews,
    )


@pytest.mark.parametrize('currency,review', [
    # EUR listing, cost currency unit never verified.
    ('EUR', {'status': 'not_comparable', 'message': 'Divisa del coste sin verificar'}),
    # GBp listing, amounts agree but the unit is not the listing unit.
    ('GBp', {'status': 'ok', 'cost_unit_verified': False}),
])
def test_cost_under_ibkr_review_without_estimate_draws_no_line(monkeypatch, currency, review):
    """Sin estimación etiquetada posible (unidad sin verificar) no hay
    línea: el gráfico no inventa la unidad que el panel tampoco enseña."""
    _patch_reviews(monkeypatch, {1: review})
    result = svc.stored_holding(
        DB([ibkr_position(currency=currency)]),
        SimpleNamespace(id=1, currency=currency),
    )
    assert result['average_cost'] is None
    assert result['notice']


@pytest.mark.parametrize('currency,cost', [('USD', 34.32), ('EUR', 120.5), ('GBP', 8.25)])
def test_review_cost_with_verified_unit_draws_same_unverified_figure_as_panel(
        monkeypatch, currency, cost):
    """Unidad verificada e importe en revisión: el panel enseña esa
    cifra como «sin verificar» (cost_unverified stored_snapshot) y el
    gráfico dibuja la misma con su aviso, para cualquier empresa."""
    _patch_reviews(monkeypatch, {1: {
        'status': 'review_required', 'message': 'Coste pendiente de revisión',
        'cost_unit_verified': True,
    }})
    result = svc.stored_holding(
        DB([ibkr_position(currency=currency, cost=cost)]),
        SimpleNamespace(id=1, currency=currency),
    )
    assert result['average_cost'] == cost
    assert 'sin verificar' in result['notice']


def test_one_masked_row_without_estimate_masks_the_whole_aggregate(monkeypatch):
    _patch_reviews(monkeypatch, {
        1: {'status': 'ok', 'cost_unit_verified': True},
        2: {'status': 'not_comparable', 'message': 'Divisa del coste sin verificar'},
    })
    result = svc.stored_holding(
        DB([ibkr_position(pid=1), ibkr_position(pid=2, qty=30, cost=120)]),
        SimpleNamespace(id=1, currency='USD'),
    )
    assert result['average_cost'] is None
    assert result['notice'] == 'Divisa del coste sin verificar'


def test_mixed_rows_weight_verified_and_unverified_costs(monkeypatch):
    _patch_reviews(monkeypatch, {
        1: {'status': 'ok', 'cost_unit_verified': True},
        2: {'status': 'review_required', 'message': 'Coste pendiente de revisión',
            'cost_unit_verified': True},
    })
    result = svc.stored_holding(
        DB([ibkr_position(pid=1), ibkr_position(pid=2, qty=30, cost=120)]),
        SimpleNamespace(id=1, currency='USD'),
    )
    assert result['average_cost'] == 115
    assert 'sin verificar' in result['notice']


def test_el_coste_medio_mixto_identifica_operaciones_y_extracto_sin_verificar(monkeypatch):
    _patch_reviews(monkeypatch, {
        1: {'status': 'review_required', 'cost_unit_verified': True,
            'cost_derived': {'average_cost': 105, 'currency': 'USD', 'trades_quantity': 10}},
        2: {'status': 'review_required', 'cost_unit_verified': True},
    })
    result = svc.stored_holding(
        DB([ibkr_position(pid=1, qty=10, cost=90), ibkr_position(pid=2, qty=30, cost=125)]),
        SimpleNamespace(id=1, currency='USD'),
    )
    assert result == {
        'average_cost': 120,
        'first_buy_date': None,
        'notice': 'Precio medio combinado: incluye operaciones importadas y coste del extracto IBKR sin verificar.',
    }


def test_solo_operaciones_conserva_el_aviso_y_excluye_filas_sin_cantidad(monkeypatch):
    _patch_reviews(monkeypatch, {
        1: {'status': 'review_required', 'cost_unit_verified': True,
            'cost_derived': {'average_cost': 105, 'currency': 'USD', 'trades_quantity': 10}},
        2: {'status': 'review_required', 'cost_unit_verified': True},
    })
    result = svc.stored_holding(
        DB([ibkr_position(pid=1, qty=10, cost=90), ibkr_position(pid=2, qty=0, cost=125)]),
        SimpleNamespace(id=1, currency='USD'),
    )
    assert result['average_cost'] == 105
    assert result['notice'].startswith('Precio medio estimado desde tus operaciones importadas')


def test_verified_ibkr_cost_still_computes_weighted_cost(monkeypatch):
    _patch_reviews(monkeypatch, {1: {'status': 'ok', 'cost_unit_verified': True}})
    result = svc.stored_holding(DB([ibkr_position()]),
                                SimpleNamespace(id=1, currency='USD'))
    assert result == {'average_cost': 100, 'first_buy_date': None}


def test_manual_position_never_consults_ibkr_reconciliation(monkeypatch):
    monkeypatch.setattr(svc, 'current_holding_starts', lambda *args: {})

    def explode(db, positions):  # pragma: no cover - must not be called
        raise AssertionError('manual cost must not be reconciled as IBKR')

    monkeypatch.setattr(
        'app.services.ibkr_cost_reconciliation.reconcile_ibkr_costs', explode)
    manual = SimpleNamespace(id=1, quantity=10, average_cost=100,
                             currency='USD', source='manual')
    result = svc.stored_holding(DB([manual]), SimpleNamespace(id=1, currency='USD'))
    assert result == {'average_cost': 100, 'first_buy_date': None}


def test_long_plus_short_has_no_single_average_cost_line(monkeypatch):
    monkeypatch.setattr(svc, 'current_holding_starts', lambda *args: {})
    result = svc.stored_holding(
        DB([position(qty=10, cost=100), position(qty=-9, cost=50)]),
        SimpleNamespace(id=1, currency='USD'),
    )
    assert result['average_cost'] is None
    assert result['notice']


def test_thesis_memo_masks_review_cost_and_dates_stored_price(monkeypatch):
    """The downloadable memo is another surface: no raw cost/P&L fact
    while Cartera masks it, and the stored price carries its date."""
    from app.services import thesis_memo

    monkeypatch.setattr(
        'app.services.ibkr_cost_reconciliation.reconcile_ibkr_costs',
        lambda db, positions: {7: {'status': 'review_required',
                                   'cost_unit_verified': True}},
    )
    held = SimpleNamespace(
        id=7, quantity=10, portfolio_id=None, average_cost=100,
        currency='USD', base_currency='EUR', valuation_hold_reason=None,
        market_price=25.53, market_value_native=255.3, market_value_base=None,
        unrealized_pnl_base=-700, as_of=date(2026, 12, 16),
        statement_as_of=None, source='ibkr_flex',
    )

    class MemoDB:
        info = {'tenant_id': 1}

        def scalars(self, query):
            return SimpleNamespace(all=lambda: [held])

        def scalar(self, query):
            return None

    lines = thesis_memo._position_lines(
        MemoDB(), SimpleNamespace(id=1, ticker='ASTS', currency='USD'),
        money=lambda value, currency: f'{value} {currency}',
        day=lambda value: value.isoformat(),
        pct=lambda value, decimals=2: f'{value} %',
        tr=lambda es, en: es,
    )
    text = '\n'.join(lines)
    assert 'en revisión (coste IBKR sin conciliar)' in text
    assert '100 USD' not in text
    assert 'Plusvalía latente' not in text
    assert '25.53 USD (2026-12-16)' in text


def test_masked_cost_with_ledger_estimate_draws_labelled_line(monkeypatch):
    """Same labelled estimate Cartera shows (cost_derived): the chart
    draws it with its notice instead of a hole next to a panel that
    does show the figure."""
    _patch_reviews(monkeypatch, {1: {
        'status': 'review_required', 'message': 'Coste pendiente de revisión',
        'cost_unit_verified': True,
        'cost_derived': {'average_cost': 87.5, 'currency': 'USD',
                         'basis': 'trades_ledger', 'trades_quantity': 10},
    }})
    result = svc.stored_holding(
        DB([ibkr_position()]),
        SimpleNamespace(id=1, currency='USD'),
    )
    assert result['average_cost'] == 87.5
    assert 'estimado desde tus operaciones' in result['notice']
