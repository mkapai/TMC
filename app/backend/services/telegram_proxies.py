from sqlalchemy import select, update

from database import db_manager
from models import TelegramClient, TelegramProxy
from services.delivery_secret_store import get_delivery_secret_store


async def reserve_proxy(db, proxy_id):
    """Serialize binding with deletion, including on SQLite without FK enforcement."""
    if proxy_id is None:
        return True
    result = await db.execute(update(TelegramProxy).where(TelegramProxy.id == proxy_id)
                              .values(name=TelegramProxy.name))
    return result.rowcount == 1


def telethon_config(proxy):
    password = get_delivery_secret_store().decrypt(proxy.encrypted_password) if proxy.encrypted_password else None
    return (proxy.protocol, proxy.host, proxy.port, True, proxy.username, password)


async def client_proxy(client_id):
    async with db_manager.async_session() as db:
        row = (await db.execute(select(TelegramClient.proxy_id, TelegramProxy)
               .outerjoin(TelegramProxy, TelegramProxy.id == TelegramClient.proxy_id)
               .where(TelegramClient.client_id == client_id))).first()
        if not row or row.proxy_id is None:
            return None, None
        if row.TelegramProxy is None:
            raise ValueError("客户端关联的代理不存在")
        return row.proxy_id, telethon_config(row.TelegramProxy)
