"""Nombre publico congelado en comentarios de tesis.

Revision ID: 0147_comment_author_username
Revises: 0146_news_company_date_idx

Fase 3 (comunidad): los comentarios nuevos muestran el nombre de usuario
elegido en lugar del seudonimo por empresa. Columna nullable: las filas
existentes se quedan como estan (seudonimo), sin tocar datos. Solo DDL
aditivo; el despliegue sigue la regla de backup previo de AGENTS.md.
"""

import sqlalchemy as sa

from alembic import op

revision = "0147_comment_author_username"
down_revision = "0146_news_company_date_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "thesis_comments",
        sa.Column("author_username", sa.String(20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("thesis_comments", "author_username")
