"""strategy_lab_preregistrations: pre-registro inmutable de hipotesis y reglas del Strategy Lab.

Aditiva y reversible. Si la tabla ya existe (``init_db`` ejecuta ``create_all``) solo se adopta cuando
las columnas coinciden por nombre; si no, falla sin tocar nada. Downgrade borra la tabla si existe.
"""

import sqlalchemy as sa

from alembic import op

revision = "0167_strategy_lab_preregistrations"
down_revision = "0166_strategy_lab_holdout_entries"
branch_labels = None
depends_on = None

_TABLE = "strategy_lab_preregistrations"
_COLS = {
    "id",
    "tenant_id",
    "sha",
    "nombre",
    "hipotesis",
    "reglas",
    "grid",
    "version",
    "panel_huella",
    "datos_hasta",
    "created_at",
    "updated_at",
}
_IX_T = "ix_strategy_lab_preregistrations_tenant_id"
_IX_N = "ix_strategy_lab_preregistrations_nombre"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(_TABLE):
        found = {c["name"] for c in inspector.get_columns(_TABLE)}
        if found != _COLS:
            raise RuntimeError(
                f"0167_strategy_lab_preregistrations: la tabla preexistente no coincide (columnas {sorted(found)});"
                " no se adopta ni se modifica nada."
            )
        return
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("sha", sa.String(64), nullable=False),
        sa.Column("nombre", sa.String(160), nullable=False),
        sa.Column("hipotesis", sa.Text(), nullable=False),
        sa.Column("reglas", sa.JSON(), nullable=False),
        sa.Column("grid", sa.JSON(), nullable=False),
        sa.Column("version", sa.String(60), nullable=False),
        sa.Column("panel_huella", sa.String(64), nullable=False),
        sa.Column("datos_hasta", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "sha", name="uq_strategy_lab_prereg_tenant_sha"),
    )
    op.create_index(_IX_T, _TABLE, ["tenant_id"])
    op.create_index(_IX_N, _TABLE, ["nombre"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(_TABLE):
        op.drop_table(_TABLE)
