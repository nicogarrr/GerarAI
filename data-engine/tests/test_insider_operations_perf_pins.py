"""Fiabilidad r18: /api/insider/operations no hidrata entidades completas.

En produccion (2026-12-13) la lectura tardaba ~0,92 s con solo ~0,08 s de
SQL: el resto era hidratar InsiderTransaction+InsiderFiling de todo el
historico de las seguidas. El pin fija que el SQL solo pide las columnas
que el agregado usa y que el resultado no cambia.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.models.entities import Base, Position
from app.services.insider_operations import insider_operations
from tests.test_insider_operations import _company, _filing, _tx


def test_operations_selects_only_aggregated_columns():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    company = _company(db, "RKLB", "Rocket Lab USA, Inc.")
    db.add(Position(company_id=company.id, quantity=100))
    db.commit()
    filing = _filing(db, "RKLB", "acc-1")
    _tx(db, filing, fp_suffix="-1", code="P", is_derivative=False,
        tx_date=date.today().isoformat(), insider="Ada", role="director",
        officer_title=None, shares=10, value=100.0)
    db.expunge_all()

    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        payload = insider_operations(db)
    finally:
        event.remove(engine, "before_cursor_execute", _record)

    assert payload["companies"][0]["totals"]["buy"]["value"] == 100.0
    tx_selects = [s for s in statements if "insider_transactions" in s and "JOIN" in s.upper()]
    assert tx_selects, "la lectura debe consultar las transacciones"
    for statement in tx_selects:
        # La deduplicación sí usa data_quality y fingerprint. Mantén fuera
        # la metadata de filing/ingesta que no usa ni el agregado ni el dedupe.
        assert "insider_transactions.source_url" not in statement
        assert "insider_filings.source_url" not in statement
        assert "insider_filings.index_url" not in statement
        assert "insider_filings.parser_version" not in statement
        assert "insider_filings.error" not in statement
