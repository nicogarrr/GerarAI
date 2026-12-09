"""strategy_lab_holdout_entries: libro del holdout del Strategy Lab por tenant.

Aditiva y reversible. Si la tabla ya existe (``init_db`` ejecuta ``create_all``) solo se adopta cuando
las columnas coinciden por nombre; si no, falla sin tocar nada. Downgrade borra la tabla si existe,
adoptada o creada aqui (no lleva registro de adopcion).
"""

import sqlalchemy as sa

from alembic import op

revision = "0166_strategy_lab_holdout_entries"
down_revision = "0165_market_bars"
branch_labels = None
depends_on = None

_TABLE = "strategy_lab_holdout_entries"
_COLS = {"id", "tenant_id", "huella", "nombre", "orden", "estado", "resultado", "created_at", "updated_at"}
_IX = "ix_strategy_lab_holdout_entries_tenant_id"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(_TABLE):
        found = {c["name"] for c in inspector.get_columns(_TABLE)}
        if found != _COLS:
            raise RuntimeError(
                f"0166_strategy_lab_holdout_entries: la tabla preexistente no coincide (columnas {sorted(found)});"
                " no se adopta ni se modifica nada."
            )
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("huella", sa.String(64), nullable=False),
        sa.Column("nombre", sa.String(160), nullable=False),
        sa.Column("orden", sa.Integer(), nullable=False),
        sa.Column("estado", sa.String(40), nullable=False),
        sa.Column("resultado", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "huella", name="uq_strategy_lab_holdout_tenant_huella"),
        sa.UniqueConstraint("tenant_id", "orden", name="uq_strategy_lab_holdout_tenant_orden"),
    )
    op.create_index(_IX, _TABLE, ["tenant_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(_TABLE):
        op.drop_table(_TABLE)
