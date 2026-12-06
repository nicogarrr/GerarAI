"""Conteos del consenso de analistas: nullable (ausente != 0).

Revision ID: 0159_analyst_consensus_nullable
Revises: 0158_error_watcher

Veracidad de dinero (escaneo de seguridad semanal, 6-dic-2026): las columnas
strong_buy/buy/hold/sell/strong_sell eran NOT NULL con server_default 0 y la
captura hacia ``int(value or 0)``: una categoria que Finnhub NO publica se
guardaba y se servia como "0 analistas". Ahora NULL = ausente y 0 = la fuente
publico cero; se quita tambien el server_default para que un INSERT sin la
columna quede NULL y no 0 silencioso.

DROP NOT NULL es permisivo: no invalida datos existentes ni exige
verificacion de prod (al reves que un SET NOT NULL). Guard por inspector:
idempotente. En sqlite, batch_alter_table reconstruye la tabla.

Las filas YA guardadas con 0 falsos no se reescriben aqui: el payload crudo
de Finnhub esta en la columna ``payload`` y permite distinguirlos; un
backfill es una decision aparte.

NO desplegar en produccion hasta que Nico lo decida.
"""

import sqlalchemy as sa

from alembic import op

revision = "0159_analyst_consensus_nullable"
down_revision = "0158_error_watcher"
branch_labels = None
depends_on = None

TABLE = "analyst_consensus_snapshots"
COLUMNAS = ("strong_buy", "buy", "hold", "sell", "strong_sell")


def _pendiente(bind, columna: str) -> bool:
    return any(
        c["name"] == columna and (not c["nullable"] or c["default"] is not None)
        for c in sa.inspect(bind).get_columns(TABLE)
    )


def upgrade() -> None:
    bind = op.get_bind()
    if not any(_pendiente(bind, c) for c in COLUMNAS):
        return
    with op.batch_alter_table(TABLE, schema=None) as batch_op:
        for columna in COLUMNAS:
            if _pendiente(bind, columna):
                batch_op.alter_column(columna, existing_type=sa.Integer(), nullable=True, server_default=None)


def downgrade() -> None:
    # Falla si hay NULLs (la columna vuelve a NOT NULL): es lo correcto, un
    # downgrade que convirtiera ausentes en 0 reintroduciria el defecto.
    bind = op.get_bind()
    if all(_pendiente(bind, c) for c in COLUMNAS):
        return
    with op.batch_alter_table(TABLE, schema=None) as batch_op:
        for columna in COLUMNAS:
            if not _pendiente(bind, columna):
                batch_op.alter_column(columna, existing_type=sa.Integer(), nullable=False, server_default="0")
