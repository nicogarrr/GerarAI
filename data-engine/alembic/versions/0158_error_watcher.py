"""Vigilante de error_events: estados reabierto/ignorado, resolved_at, last_notified_at y series.

Revision ID: 0158_error_watcher
Revises: 0157_error_events_front_meta

Cambios, todos sobre tablas pequenas (una fila por firma):
- ``error_events``: dos columnas NULL sin default (cambio de catalogo, sin
  reescribir filas) y el CHECK de ``status`` ampliado con ``reabierto`` e
  ``ignorado`` (DROP + ADD CONSTRAINT: toma un bloqueo corto sobre una tabla
  pequena; el ADD valida las filas existentes, todas con estados antiguos).
- ``error_event_buckets``: tabla nueva, PK (signature, bucket_start), cubos de
  5 min. Una escritura por error (upsert del cubo); el vigilante purga >48 h.
- ``error_watch_state``: tabla clave-valor nueva (avisos del dia, resumen por
  hora, reintentos); el vigilante purga >48 h.

Downgrade: ``reabierto`` vuelve a ``nuevo`` e ``ignorado`` a ``resuelto`` antes
de restaurar el CHECK antiguo, y se borran las tablas y columnas nuevas.

EXPLAIN: NO medido aqui (sin servidor PostgreSQL). Pendiente de que el piloto lo
ejecute en una BD scratch migrada, con filas sinteticas, sobre las consultas del
vigilante (ver app/services/error_watcher.py):
  EXPLAIN (ANALYZE, BUFFERS) select * from error_events
    where status in ('nuevo','reabierto') order by last_seen desc;
  EXPLAIN (ANALYZE, BUFFERS) select sum(count) from error_event_buckets
    where signature = 'x' and bucket_start >= now() - interval '1 hour';
  EXPLAIN (ANALYZE, BUFFERS) delete from error_event_buckets
    where bucket_start < now() - interval '48 hours';
La PK (signature, bucket_start) sirve las dos primeras de buckets; el borrado
por bucket_start recorre una tabla de, como mucho, firmas x 576 cubos: se
mide antes de afirmar que no hace falta un indice propio.
"""

import sqlalchemy as sa

from alembic import op

revision = "0158_error_watcher"
down_revision = "0157_error_events_front_meta"
branch_labels = None
depends_on = None

TABLE = "error_events"
OLD_CHECK = "status in ('nuevo','en_curso','resuelto')"
NEW_CHECK = "status in ('nuevo','en_curso','resuelto','reabierto','ignorado')"


def _swap_check(expression: str) -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint("ck_error_events_status", type_="check")
        batch.create_check_constraint("ck_error_events_status", expression)


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(TABLE, sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True))
    _swap_check(NEW_CHECK)
    op.create_table(
        "error_event_buckets",
        sa.Column("signature", sa.String(64), primary_key=True),
        sa.Column("bucket_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "error_watch_state",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("value", sa.String(200), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("error_watch_state")
    op.drop_table("error_event_buckets")
    op.execute(sa.text("update error_events set status = 'nuevo' where status = 'reabierto'"))
    op.execute(sa.text("update error_events set status = 'resuelto' where status = 'ignorado'"))
    _swap_check(OLD_CHECK)
    op.drop_column(TABLE, "last_notified_at")
    op.drop_column(TABLE, "resolved_at")
