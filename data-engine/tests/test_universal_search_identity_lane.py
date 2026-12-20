"""Carril de identidad FTS con deadline propio (Biblioteca 2026-12-20).

El carril de identidad (autor/titulo/ticker/URL) no tiene indice y iba
en la misma sentencia SQL que el carril de cuerpo (GIN): su barrido
bajo saturacion retenia tambien los aciertos del cuerpo y la respuesta
vencia en cliente aunque el indice semantico estuviera al 100 %.
Ahora se ejecuta por separado con statement_timeout local en un
savepoint: si Postgres lo cancela (57014) se sirven los fragmentos del
cuerpo con identity_status=unavailable:TimeoutError; cualquier otro
error propaga, porque degradarlo seria fingir un cero.
"""

from contextlib import contextmanager

import pytest
from sqlalchemy.exc import DBAPIError

from app.services.universal_search_service import UniversalSearchService


class _Result:
    def __init__(self, rows=(), scalar=None):
        self._rows = list(rows)
        self._scalar = scalar

    def all(self):
        return self._rows

    def scalar(self):
        return self._scalar


class _FakeSession:
    """Sesion minima: SHOW + set_config + carril, con fallo inyectable."""

    def __init__(self, lane_error=None):
        self.lane_error = lane_error
        self.calls = []

    @contextmanager
    def begin_nested(self):
        yield

    def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, params))
        if sql.startswith("SHOW"):
            return _Result(scalar="20s")
        if "set_config" in sql:
            return _Result()
        if self.lane_error is not None:
            raise self.lane_error
        return _Result(rows=[(7, 0.5), (9, 0.25)])


def _dbapi_error(pgcode):
    orig = Exception("cancelled")
    orig.pgcode = pgcode
    return DBAPIError("SELECT ...", {}, orig)


def test_identity_lane_timeout_degrades_to_body_only():
    db = _FakeSession(lane_error=_dbapi_error("57014"))
    rows, timed_out = UniversalSearchService._lane_rows_with_deadline(
        db, "SELECT identity lane", 4_000,
    )
    assert rows == []
    assert timed_out is True
    # El deadline se fija local al savepoint, no a la sesion entera.
    set_calls = [params for sql, params in db.calls if "set_config" in sql]
    assert set_calls == [{"value": "4000ms"}]


def test_identity_lane_other_errors_propagate():
    db = _FakeSession(lane_error=_dbapi_error("42P01"))
    with pytest.raises(DBAPIError):
        UniversalSearchService._lane_rows_with_deadline(
            db, "SELECT identity lane", 4_000,
        )


def test_identity_lane_success_restores_statement_timeout():
    db = _FakeSession()
    rows, timed_out = UniversalSearchService._lane_rows_with_deadline(
        db, "SELECT identity lane", 4_000,
    )
    assert rows == [(7, 0.5), (9, 0.25)]
    assert timed_out is False
    set_calls = [params for sql, params in db.calls if "set_config" in sql]
    assert set_calls == [{"value": "4000ms"}, {"value": "20s"}]
