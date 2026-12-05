"""Move Telegram proxy selection to individual clients."""
import sqlalchemy as sa
from alembic import op

revision = "20261205_client_proxies"
down_revision = "20261205_message_categories"
branch_labels = None
depends_on = None


def upgrade():
    proxies = op.create_table("telegram_proxies",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("protocol", sa.String(10), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer, nullable=False),
        sa.Column("username", sa.String(255)),
        sa.Column("encrypted_password", sa.Text),
    )
    with op.batch_alter_table("telegram_clients") as batch:
        batch.add_column(sa.Column("proxy_id", sa.Integer))
        batch.create_foreign_key("fk_telegram_client_proxy", "telegram_proxies", ["proxy_id"], ["id"], ondelete="RESTRICT")
        batch.create_index("ix_telegram_clients_proxy_id", ["proxy_id"])

    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT count(*) FROM telegram_clients")):
        from config import Config
        from services.delivery_secret_store import get_delivery_secret_store
        if Config.ENABLE_PROXY and Config.PROXY_HOST:
            protocol = Config.PROXY_TYPE.lower()
            result = connection.execute(proxies.insert().values(
                name="原全局代理", protocol=protocol if protocol in ("socks4", "socks5") else "http",
                host=Config.PROXY_HOST, port=int(Config.PROXY_PORT), username=Config.PROXY_USERNAME or None,
                encrypted_password=get_delivery_secret_store().encrypt(Config.PROXY_PASSWORD) if Config.PROXY_PASSWORD else None,
            ))
            connection.execute(sa.text("UPDATE telegram_clients SET proxy_id=:id"), {"id": result.inserted_primary_key[0]})


def downgrade():
    with op.batch_alter_table("telegram_clients") as batch:
        batch.drop_index("ix_telegram_clients_proxy_id")
        batch.drop_constraint("fk_telegram_client_proxy", type_="foreignkey")
        batch.drop_column("proxy_id")
    op.drop_table("telegram_proxies")
