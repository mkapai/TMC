from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import get_enhanced_bot
from database import get_db
from models import TelegramClient, TelegramProxy
from services.delivery_secret_store import get_delivery_secret_store
from services.telegram_proxies import telethon_config

router = APIRouter()


class ProxyInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    protocol: Literal["http", "socks4", "socks5"]
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    username: str | None = Field(default=None, max_length=255)
    password: str | None = None


def live_bindings():
    bot = get_enhanced_bot()
    result = {}
    for client in bot.multi_client_manager.clients.values() if bot else ():
        proxy_id = getattr(client, "active_proxy_id", None)
        if proxy_id and (client.running or (client.thread and client.thread.is_alive())
                         or client.login_lock.locked() or (client.client and client.client.is_connected())):
            result.setdefault(proxy_id, set()).add(client.client_id)
    return result


@router.get("")
async def list_proxies(db: AsyncSession = Depends(get_db)):
    used = live_bindings()
    bindings = await db.execute(select(TelegramClient.proxy_id, TelegramClient.client_id)
                                .where(TelegramClient.proxy_id.is_not(None)))
    for proxy_id, client_id in bindings:
        used.setdefault(proxy_id, set()).add(client_id)
    proxies = await db.scalars(select(TelegramProxy).order_by(TelegramProxy.id))
    return [{"id": p.id, "name": p.name, "protocol": p.protocol, "host": p.host, "port": p.port,
             "username": p.username, "has_password": bool(p.encrypted_password),
             "clients": sorted(used.get(p.id, ()))} for p in proxies]


def configure(proxy, values):
    proxy.name = values.name.strip()
    proxy.host = values.host.strip()
    if not proxy.name or not proxy.host:
        raise HTTPException(422, "代理名称和地址不能为空")
    proxy.protocol = values.protocol
    proxy.port = values.port
    proxy.username = values.username or None
    if values.password is not None:
        proxy.encrypted_password = get_delivery_secret_store().encrypt(values.password) if values.password else None


@router.post("")
async def create_proxy(values: ProxyInput, db: AsyncSession = Depends(get_db)):
    proxy = TelegramProxy()
    configure(proxy, values)
    db.add(proxy)
    await db.commit()
    return {"id": proxy.id}


async def get_proxy(proxy_id, db):
    proxy = await db.get(TelegramProxy, proxy_id)
    if not proxy:
        raise HTTPException(404, "代理不存在")
    return proxy


@router.put("/{proxy_id}")
async def update_proxy(proxy_id: int, values: ProxyInput, db: AsyncSession = Depends(get_db)):
    configure(await get_proxy(proxy_id, db), values)
    await db.commit()
    return {"success": True}


@router.delete("/{proxy_id}")
async def delete_proxy(proxy_id: int, db: AsyncSession = Depends(get_db)):
    await get_proxy(proxy_id, db)
    if proxy_id not in live_bindings():
        bound = select(TelegramClient.id).where(TelegramClient.proxy_id == proxy_id).exists()
        result = await db.execute(delete(TelegramProxy).where(TelegramProxy.id == proxy_id, ~bound))
        if result.rowcount:
            await db.commit()
            return {"success": True}
    raise HTTPException(409, "代理仍有客户端关联或连接，请先切换代理并重启使用旧连接的客户端")


@router.post("/{proxy_id}/test")
async def test_connection(proxy_id: int, db: AsyncSession = Depends(get_db)):
    from python_socks import ProxyType
    from python_socks.async_.asyncio import Proxy
    protocol, host, port, _, username, password = telethon_config(await get_proxy(proxy_id, db))
    proxy = Proxy.create(ProxyType[protocol.upper()], host, port, username, password, rdns=True)
    try:
        sock = await proxy.connect("telegram.org", 443, timeout=8)
        sock.close()
    except Exception as exc:
        raise HTTPException(400, "通过代理连接 Telegram 失败，请检查地址、认证和网络") from exc
    return {"success": True}
