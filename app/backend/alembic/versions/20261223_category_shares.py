"""Assign random numeric short URLs to active category shares."""
import secrets

from alembic import op
import sqlalchemy as sa

revision = "20261223_category_shares"
down_revision = "20261207_collection_resources"
branch_labels = None
depends_on = None


def upgrade():
    shares = op.create_table(
        "category_shares",
        sa.Column("code", sa.String(10), primary_key=True),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("message_categories.id", ondelete="SET NULL"), unique=True),
    )
    ids = op.get_bind().execute(sa.text("SELECT id FROM message_categories WHERE share_token IS NOT NULL"))
    rows = {}
    for category_id in ids.scalars():
        while True:
            start = 10 ** (5 + secrets.randbelow(3))
            code = str(start + secrets.randbelow(9 * start))
            if code not in rows:
                rows[code] = category_id
                break
    if rows:
        op.bulk_insert(shares, [{"code": code, "category_id": category_id} for code, category_id in rows.items()])


def downgrade():
    op.drop_table("category_shares")
