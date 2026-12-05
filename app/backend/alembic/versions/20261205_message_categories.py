"""Convert forwarding rules to collection rules and add shareable categories."""
from alembic import op
import sqlalchemy as sa

revision = "20261205_message_categories"
down_revision = "20260827_cleanup_rule_targets"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("message_categories",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False, unique=True),
        sa.Column("share_token", sa.String(64), unique=True),
    )
    op.create_table("message_category_members",
        sa.Column("category_id", sa.Integer, sa.ForeignKey("message_categories.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("message_id", sa.Integer, sa.ForeignKey("queued_messages.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_message_category_members_message_id", "message_category_members", ["message_id"])
    op.execute("DELETE FROM rule_delivery_targets")
    op.execute("UPDATE forward_rules SET delivery_mode='manual'")
    op.execute("""UPDATE delivery_jobs SET status='cancelled', next_retry_at=NULL
        WHERE status IN ('pending','retry_wait','sending') AND message_id IN
        (SELECT id FROM queued_messages WHERE delivery_mode='auto')""")
    op.execute("""UPDATE queued_messages SET status=CASE WHEN EXISTS
        (SELECT 1 FROM delivery_jobs j WHERE j.message_id=queued_messages.id AND j.status='sent')
        THEN 'partially_sent' ELSE 'pending_review' END, error_message=NULL
        WHERE delivery_mode='auto' AND status IN ('queued','sending','failed')""")
    op.execute("UPDATE queued_messages SET selected_target_ids='[]', delivery_mode='manual' WHERE delivery_mode='auto'")


def downgrade():
    op.drop_table("message_category_members")
    op.drop_table("message_categories")
