"""Huella de datos del informe fiscal persistido.

Revision ID: 0142_tax_report_data_fingerprint
Revises: 0140_news_url_idx

Un TaxReport guardaba sus cifras pero no qué datos las produjeron: tras añadir,
editar o borrar una operación, caja o dividendo, GET /taxes/report seguía
devolviendo persisted=True con cifras viejas. La huella (hash/count/updated_at
por grupo) se guarda junto al informe y se compara al leer. Los informes
anteriores quedan con NULL: se marcan stale, nunca vigentes por error.
"""

import sqlalchemy as sa

from alembic import op

revision = "0142_tax_report_data_fingerprint"
down_revision = "0141_transaction_credit_cash"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tax_reports") as batch_op:
        batch_op.add_column(sa.Column("data_fingerprint", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tax_reports") as batch_op:
        batch_op.drop_column("data_fingerprint")
