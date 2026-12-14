"""Patrimonio manual: deuda, inmuebles y cripto declarados por el usuario.

Importes declarados a una fecha, sin verificar ni valorar en vivo. Tabla
nueva y aditiva: el binario anterior convive con ella sin leerla.
"""
import sqlalchemy as sa

from alembic import op

revision = "0181_manual_net_worth_items"
down_revision = "0180_company_forum"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    # init_db también puede haber creado ya la tabla en una BD local.
    if "manual_net_worth_items" in tables:
        return
    op.create_table(
        "manual_net_worth_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("currency", sa.String(10), nullable=False),
        sa.Column("amount", sa.Numeric(20, 2), nullable=False),
        sa.Column("quantity", sa.Numeric(28, 10), nullable=True),
        sa.Column("symbol", sa.String(20), nullable=True),
        sa.Column("source", sa.String(80), nullable=False, server_default="manual"),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('debt', 'real_estate', 'crypto')",
            name="ck_manual_net_worth_kind",
        ),
        sa.CheckConstraint(
            "amount >= 0", name="ck_manual_net_worth_amount_non_negative"
        ),
        sa.CheckConstraint(
            "quantity IS NULL OR quantity > 0",
            name="ck_manual_net_worth_quantity_positive",
        ),
    )
    op.create_index(
        "ix_manual_net_worth_items_tenant_id", "manual_net_worth_items", ["tenant_id"]
    )
    op.create_index("ix_manual_net_worth_items_kind", "manual_net_worth_items", ["kind"])
    op.create_index(
        "ix_manual_net_worth_items_currency", "manual_net_worth_items", ["currency"]
    )
    op.create_index(
        "ix_manual_net_worth_tenant_kind",
        "manual_net_worth_items",
        ["tenant_id", "kind"],
    )


def downgrade() -> None:
    # Retroceder el código no requiere retroceder la BD. Nunca descartar
    # partidas declaradas por el usuario en un downgrade de mantenimiento.
    if op.get_bind().scalar(sa.text("SELECT 1 FROM manual_net_worth_items LIMIT 1")):
        raise RuntimeError(
            "Hay patrimonio manual declarado. Conserva la tabla al revertir la aplicación."
        )
    op.drop_table("manual_net_worth_items")
