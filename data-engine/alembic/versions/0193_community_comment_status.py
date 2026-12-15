"""Moderation state for comments on uploaded community theses."""

import re
from html import unescape

import sqlalchemy as sa

from alembic import op

revision = "0193_community_comment_status"
down_revision = "0192_comunidad_social"
branch_labels = None
depends_on = None

_TABLE = "community_thesis_comments"
# Snapshot of the ingress rule. Migrations must not import mutable app code.
_MARKUP_RE = re.compile(r"[<>`]|\[[^\]]*\]\([^)]*\)|(^|\s)[*_#]{1,3}\S")


def upgrade() -> None:
    op.add_column(_TABLE, sa.Column("status", sa.String(16), nullable=False,
                                   server_default="visible"))
    conn = op.get_bind()
    comments = sa.table(_TABLE, sa.column("id", sa.Integer), sa.column("body", sa.Text),
                        sa.column("status", sa.String(16)))
    cursor = 0
    while True:
        rows = conn.execute(sa.select(comments.c.id, comments.c.body)
                            .where(comments.c.id > cursor).order_by(comments.c.id)
                            .limit(500)).all()
        if not rows:
            break
        cursor = rows[-1].id
        hidden_ids = [row.id for row in rows if _MARKUP_RE.search(unescape(row.body or ""))]
        if hidden_ids:
            # Retain authorship for privacy/export, but don't present legacy
            # non-plain text to readers or notify about it.
            conn.execute(comments.update().where(comments.c.id.in_(hidden_ids)).values(status="hidden"))


def downgrade() -> None:
    conn = op.get_bind()
    comments = sa.table(_TABLE, sa.column("status", sa.String(16)))
    if conn.scalar(sa.select(sa.literal(1)).where(comments.c.status != "visible").limit(1)):
        raise RuntimeError("Removing moderation state would republish removed or hidden comments")
    op.drop_column(_TABLE, "status")
