"""Movimientos duplicados exactos: señalados y fuera del cálculo fiscal.

Una doble importación no debe duplicar el coste FIFO ni los dividendos;
dos ejecuciones reales del bróker (external_id distinto, u hora distinta)
no son duplicados aunque coincidan en importe.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services.tax_assistant_service import build_review_queue
from app.services.tax_report_service import find_duplicate_movements

COMPANY = SimpleNamespace(ticker="AAPL")


def _tx(tx_id, **over):
    base = dict(
        id=tx_id, portfolio_id=1, trade_date=date(2025, 3, 4), action="buy",
        quantity=Decimal("10"), price=Decimal("100"), fees=Decimal("1"),
        currency="USD", external_id=None, raw_payload={},
    )
    base.update(over)
    return SimpleNamespace(**base)


def test_exact_copy_is_flagged_and_excluded():
    ids, duplicates = find_duplicate_movements(
        [(_tx(1), COMPANY), (_tx(2), COMPANY), (_tx(3, price=Decimal("101")), COMPANY)]
    )
    assert ids == {2}
    assert len(duplicates) == 1
    assert duplicates[0]["ticker"] == "AAPL"
    assert duplicates[0]["action"] == "buy"
    assert "duplicado" in duplicates[0]["reason"]


def test_broker_executions_with_distinct_external_id_are_not_duplicates():
    ids, duplicates = find_duplicate_movements([
        (_tx(1, external_id="exec-1"), COMPANY),
        (_tx(2, external_id="exec-2"), COMPANY),
    ])
    assert ids == set() and duplicates == []


def test_different_execution_time_or_portfolio_is_not_duplicate():
    ids, _ = find_duplicate_movements([
        (_tx(1, raw_payload={"dateTime": "20250304;101500"}), COMPANY),
        (_tx(2, raw_payload={"dateTime": "20250304;153000"}), COMPANY),
        (_tx(3, portfolio_id=2), COMPANY),
    ])
    assert ids == set()


def test_non_taxable_rows_are_ignored():
    ids, duplicates = find_duplicate_movements([
        (_tx(1, action="deposit"), COMPANY),
        (_tx(2, action="deposit"), COMPANY),
    ])
    assert ids == set() and duplicates == []


def test_review_queue_counts_duplicates_and_unclassified():
    report = {"summary": {
        "duplicate_movements": [
            {"ticker": "AAPL", "date": "2025-03-04", "currency": "USD",
             "reason": "movimiento duplicado exacto"},
        ],
        "unclassified_rows": [
            {"ticker": "XYZ", "date": "2025-03-05", "reason": "sin clasificar"},
        ],
        "pending_split": ["TSLA"],
        "mixed_currency": ["NESN.SW"],
    }, "filing": {}}
    queue = build_review_queue(report, False)
    assert [(e["source"], e["kind"]) for e in queue] == [
        ("ventas", "mixed_currency"),
        ("ventas", "pending_split"),
        ("duplicados", "duplicate_movements"),
        ("sin_clasificar", "unclassified_rows"),
    ]
