"""Store the public name and avatar for each shared category."""
from alembic import op
import sqlalchemy as sa

revision = "20261205_category_profile"
down_revision = "20261205_client_proxies"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("message_categories", sa.Column("display_name", sa.String(100)))
    op.add_column("message_categories", sa.Column("avatar_url", sa.String(2048)))


def downgrade():
    with op.batch_alter_table("message_categories") as batch:
        batch.drop_column("avatar_url")
        batch.drop_column("display_name")
