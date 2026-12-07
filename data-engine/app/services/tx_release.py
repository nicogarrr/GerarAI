"""Liberar la transaccion de lectura antes de red/CPU largas (EV-5007)."""
from __future__ import annotations

from typing import Any


def release_read_transaction(db: Any) -> None:
    """Commit si hay transaccion abierta que no es un savepoint.

    Postgres mata la conexion tras ``idle_in_transaction_session_timeout``
    (120 s) si el cliente la deja abierta esperando red. Falla cerrado: si el
    commit falla, la excepcion sube y no se sigue con la red. Dentro de un
    savepoint no hace nada (un commit lo rompería): el llamador debe llamarlo
    fuera de ``begin_nested``.
    """
    if db.in_transaction() and not db.in_nested_transaction():
        db.commit()
