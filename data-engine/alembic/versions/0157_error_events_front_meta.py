"""error_events: metadatos de errores del front (build, ua_class, digest).

Revision ID: 0157_error_events_front_meta
Revises: 0156_error_events

Tres columnas NULL sin default en una tabla pequena (una fila por firma): en
PostgreSQL es un cambio de catalogo, sin reescribir filas ni tomar un bloqueo
largo. Sin indices nuevos (no se filtra por ellas). Guardan el ULTIMO valor
visto de la firma: SHA del build, clase de dispositivo (mobile/desktop) y
digest de Next. No llevan datos de usuario.
"""

import sqlalchemy as sa

from alembic import op

revision = "0157_error_events_front_meta"
down_revision = "0156_error_events"
branch_labels = None
depends_on = None

TABLE = "error_events"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("build", sa.String(40), nullable=True))
    op.add_column(TABLE, sa.Column("ua_class", sa.String(10), nullable=True))
    op.add_column(TABLE, sa.Column("digest", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column(TABLE, "digest")
    op.drop_column(TABLE, "ua_class")
    op.drop_column(TABLE, "build")
