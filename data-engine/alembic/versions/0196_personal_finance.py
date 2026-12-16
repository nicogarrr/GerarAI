"""Finanzas personales: saldo fuera del bróker, ingresos/gastos y retiradas.

Tablas nuevas y aditivas (``personal_finance_settings`` por tenant y
``personal_finance_entries``): el saldo fuera del bróker es un dato propio,
separado de la caja del bróker (``cash_balances``) y del patrimonio manual
(``manual_net_worth_items``), y nunca se suma a ninguno de los dos.

``plan_contributions.kind`` distingue aportación de retirada del bróker;
las filas existentes quedan como ``contribution`` por el server default,
que es lo que siempre fueron. El importe sigue siendo positivo: el signo
lo pone ``kind``.
"""

import sqlalchemy as sa

from alembic import op

revision = "0196_personal_finance"
down_revision = "0195_community_alias_projection"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    # init_db también puede haber creado ya las tablas en una BD local.
    if "personal_finance_settings" not in tables:
        op.create_table(
            "personal_finance_settings",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column(
                "tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=True
            ),
            sa.Column("outside_broker_balance", sa.Numeric(20, 2), nullable=False),
            sa.Column("currency", sa.String(10), nullable=False),
            sa.Column("balance_date", sa.Date, nullable=False),
            sa.Column("essential_monthly", sa.Numeric(20, 2), nullable=False),
            sa.Column("cushion_months", sa.Integer, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint(
                "tenant_id", name="uq_personal_finance_settings_tenant"
            ),
            sa.CheckConstraint(
                "outside_broker_balance >= 0",
                name="ck_personal_finance_balance_non_negative",
            ),
            sa.CheckConstraint(
                "essential_monthly >= 0",
                name="ck_personal_finance_essential_non_negative",
            ),
            sa.CheckConstraint(
                "cushion_months >= 0 AND cushion_months <= 24",
                name="ck_personal_finance_cushion_months",
            ),
        )
        op.create_index(
            "ix_personal_finance_settings_tenant_id",
            "personal_finance_settings",
            ["tenant_id"],
        )
    if "personal_finance_entries" not in tables:
        op.create_table(
            "personal_finance_entries",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column(
                "tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=True
            ),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("category", sa.String(80), nullable=False),
            sa.Column("essential", sa.Boolean, nullable=False, server_default="false"),
            sa.Column("amount", sa.Numeric(20, 2), nullable=False),
            sa.Column("currency", sa.String(10), nullable=False),
            sa.Column("date", sa.Date, nullable=False),
            sa.Column("note", sa.String(500), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.CheckConstraint(
                "kind IN ('income', 'expense')",
                name="ck_personal_finance_entry_kind",
            ),
            sa.CheckConstraint(
                "amount > 0", name="ck_personal_finance_entry_amount_positive"
            ),
            sa.CheckConstraint(
                "kind = 'expense' OR essential = false",
                name="ck_personal_finance_income_not_essential",
            ),
        )
        op.create_index(
            "ix_personal_finance_entries_tenant_id",
            "personal_finance_entries",
            ["tenant_id"],
        )
        op.create_index(
            "ix_personal_finance_entries_kind",
            "personal_finance_entries",
            ["kind"],
        )
        op.create_index(
            "ix_personal_finance_entries_date",
            "personal_finance_entries",
            ["date"],
        )
        op.create_index(
            "ix_personal_finance_entries_tenant_date",
            "personal_finance_entries",
            ["tenant_id", "date"],
        )

    columns = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("plan_contributions")
    }
    if "kind" not in columns:
        # Batch: SQLite no soporta ALTER de constraints y en Postgres el
        # batch emite los ALTER normales.
        with op.batch_alter_table("plan_contributions") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "kind",
                    sa.String(20),
                    nullable=False,
                    server_default="contribution",
                )
            )
            batch_op.create_check_constraint(
                "ck_plan_contribution_kind",
                "kind IN ('contribution', 'withdrawal')",
            )


def downgrade() -> None:
    # Retroceder el código no requiere retroceder la BD. Nunca descartar
    # datos declarados por el usuario en un downgrade de mantenimiento.
    for table in ("personal_finance_settings", "personal_finance_entries"):
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError(
                f"Hay datos en {table}. Conserva la tabla al revertir la aplicación."
            )
    if op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM plan_contributions WHERE kind = 'withdrawal' LIMIT 1"
        )
    ):
        raise RuntimeError(
            "Hay retiradas registradas. Conserva plan_contributions.kind al "
            "revertir la aplicación."
        )
    with op.batch_alter_table("plan_contributions") as batch_op:
        batch_op.drop_constraint("ck_plan_contribution_kind", type_="check")
        batch_op.drop_column("kind")
    op.drop_table("personal_finance_entries")
    op.drop_table("personal_finance_settings")
