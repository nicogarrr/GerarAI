"""fair_value_projection: the JSON field reader builds a PostgreSQL lateral
json_to_record projection and a plain JSON-index projection elsewhere."""
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql, sqlite

from app.services.fair_value_projection import output_reading_statement, reading_payload

FIELDS = (
    "listed_share_values", "adr_ratio", "expected_value", "base_value", "bear_value", "bull_value",
    "estimated_inputs", "valuation_label", "warnings", "value_currency", "value_per_share_basis",
    "scenario_notes", "current_price", "plausibility_warning",
    "publication_blockers", "missing_inputs",
)


def _db(dialect_name):
    return SimpleNamespace(get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name=dialect_name)))


def test_postgresql_statement_uses_lateral_json_to_record_guarded_for_non_objects():
    sql = str(output_reading_statement(_db("postgresql"), [1, 2]).compile(dialect=postgresql.dialect()))
    assert "json_to_record" in sql
    assert "LATERAL" in sql.upper()
    # Non-object payloads (null, arrays, scalars) must fall back to an empty object.
    assert "json_typeof" in sql
    for field in FIELDS:
        assert field in sql


def test_other_dialects_index_the_payload_without_lateral():
    sql = str(output_reading_statement(_db("sqlite"), [1]).compile(dialect=sqlite.dialect()))
    assert "json_to_record" not in sql
    assert "LATERAL" not in sql.upper()
    assert "valuation_model_id" in sql


def test_reading_payload_maps_columns_in_order_and_drops_the_id():
    row = (7, "lsv", "adr", 1.5, 2.5, 1.0, 3.0, ["e"], "label", ["w"], "EUR",
           "ordinary_share", {"expected": "reason"}, 8.0, {"ratio_to_price": 1.2},
           ["traceable_wacc"], ["net_debt"])
    assert reading_payload(row) == dict(zip(FIELDS, row[1:]))


def test_reading_payload_rejects_a_row_with_the_wrong_width():
    with pytest.raises(ValueError):
        reading_payload((7, "only", "three"))
