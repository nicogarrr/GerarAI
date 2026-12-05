"""Tabla error_events: una fila por firma de error, con contador (autoarreglo de bugs).

Revision ID: 0156_error_events
Revises: 0155_facts_tenant_co_upd_idx

Tabla nueva y vacia, sin tocar datos existentes; no lleva tenant ni datos de
usuario (mensaje y traceback ya redactados). Escrituras: un upsert por error
(clave unica ``signature``) acotado por limite en proceso; lecturas: el panel de
errores filtra por estado y ordena por ultima vez.

Indices y las consultas que sirven:
- ``uq_error_events_signature`` (unico): el upsert `where signature = :s`
  (Index Scan por clave unica, 1 fila).
- ``ix_error_events_status_last_seen`` (status, last_seen): el listado
  `where status = 'nuevo' order by last_seen desc limit N`.

EXPLAIN: NO medido aqui (el sandbox no tiene servidor PostgreSQL, solo el
cliente). Pendiente de que el piloto ejecute en una BD scratch migrada a head:
  EXPLAIN (ANALYZE, BUFFERS) select * from error_events where signature = 'x';
  EXPLAIN (ANALYZE, BUFFERS) select * from error_events
    where status = 'nuevo' order by last_seen desc limit 50;
Con tabla vacia el planner puede elegir Seq Scan; hay que probarlo con filas
sinteticas antes de afirmar el uso del indice.
"""

import sqlalchemy as sa

from alembic import op

revision = "0156_error_events"
down_revision = "0155_facts_tenant_co_upd_idx"
branch_labels = None
depends_on = None

TABLE = "error_events"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("signature", sa.String(64), nullable=False),
        sa.Column("component", sa.String(10), nullable=False),
        sa.Column("route", sa.String(300), nullable=True),
        sa.Column("error_type", sa.String(200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("traceback", sa.Text(), nullable=False, server_default=""),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(20), nullable=False, server_default="nuevo"),
        sa.Column("pr_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("signature", name="uq_error_events_signature"),
        sa.CheckConstraint("component in ('back','front','worker')", name="ck_error_events_component"),
        sa.CheckConstraint("status in ('nuevo','en_curso','resuelto')", name="ck_error_events_status"),
    )
    op.create_index("ix_error_events_status_last_seen", TABLE, ["status", "last_seen"])


def downgrade() -> None:
    op.drop_index("ix_error_events_status_last_seen", table_name=TABLE)
    op.drop_table(TABLE)
