"""Default collection categories and attachment cache deduplication."""
from alembic import op
import sqlalchemy as sa

revision = "20261207_collection_resources"
down_revision = "20261205_category_profile"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "rule_default_categories",
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("forward_rules.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("category_id", sa.Integer(), sa.ForeignKey("message_categories.id", ondelete="CASCADE"), primary_key=True),
    )
    op.add_column("message_resources", sa.Column("telegram_media_key", sa.String(80)))
    op.add_column("message_resources", sa.Column("cache_group", sa.String(64)))
    for column in ("sha256", "telegram_media_key"):
        op.create_index(f"ix_message_resources_{column}", "message_resources", [column])


def downgrade():
    with op.batch_alter_table("message_resources") as batch:
        batch.drop_index("ix_message_resources_sha256")
        batch.drop_index("ix_message_resources_telegram_media_key")
        batch.drop_column("cache_group")
        batch.drop_column("telegram_media_key")
    op.drop_table("rule_default_categories")
