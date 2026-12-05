import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI

from api.routes import clients, proxies
from config import Config
from database import get_db
from models import TelegramClient
from services.delivery_secret_store import get_delivery_secret_store
import telegram_client_manager as runtime


@pytest.mark.asyncio
async def test_client_binding_connection_and_delete_protection(session_factory, monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(clients.router, prefix="/clients")
    app.include_router(proxies.router, prefix="/proxies")
    async def session():
        async with session_factory() as db:
            yield db
    app.dependency_overrides[get_db] = session
    manager = runtime.MultiClientManager()
    bot = SimpleNamespace(multi_client_manager=manager, get_client_status=lambda: {})
    monkeypatch.setattr(clients, "get_enhanced_bot", lambda: bot)
    monkeypatch.setattr(proxies, "get_enhanced_bot", lambda: bot)
    monkeypatch.setattr(Config, "SESSIONS_DIR", str(tmp_path))
    constructor = Mock()
    monkeypatch.setattr(runtime, "TelegramClient", constructor)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        values = dict(name="office", host="localhost", port=1080, protocol="socks5", password="test-secret")
        pid = (await api.post("/proxies", json=values)).json()["id"]
        assert (await api.post("/clients", json=dict(client_id="a", client_type="user", api_id="1",
            api_hash="test", phone="123", proxy_id=pid))).is_success
        assert (await api.post("/clients", json=dict(client_id="b", client_type="bot", api_id="1",
            api_hash="test", bot_token="token", admin_user_id="10"))).is_success
        assert (await api.get("/clients")).json()["clients"]["a"]["proxy_id"] == pid
        listing = await api.get("/proxies")
        assert listing.json()[0]["clients"] == ["a"] and "test-secret" not in listing.text
        assert (await api.delete(f"/proxies/{pid}")).status_code == 409
        del values["password"]
        assert (await api.put(f"/proxies/{pid}", json=values)).is_success
        a, b = manager.clients["a"], manager.clients["b"]
        await a._create_client()
        assert constructor.call_args.kwargs["proxy"] == ("socks5", "localhost", 1080, True, None, "test-secret")
        await b._create_client()
        assert constructor.call_args.kwargs["proxy"] is None
        assert (await api.put("/clients/a/proxy", json={"proxy_id": pid + 100})).status_code == 404
        assert (await api.put("/clients/a/proxy", json={"proxy_id": None})).is_success
        a.running = True
        assert (await api.delete(f"/proxies/{pid}")).status_code == 409
        a.running = False
        a.client = None
        assert (await api.delete(f"/proxies/{pid}")).is_success


def test_legacy_proxy_migration(monkeypatch):
    for k, v in dict(ENABLE_PROXY=True, PROXY_HOST="example.test", PROXY_TYPE="http",
                     PROXY_PORT=8080, PROXY_USERNAME="user", PROXY_PASSWORD="test-secret").items():
        monkeypatch.setattr(Config, k, v)
    path = Path(__file__).resolve().parents[1] / "alembic/versions/20261205_client_proxies.py"
    spec = importlib.util.spec_from_file_location("proxy_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine("sqlite://").begin() as db:
        db.exec_driver_sql("CREATE TABLE telegram_clients (id INTEGER PRIMARY KEY, client_id TEXT)")
        db.exec_driver_sql("INSERT INTO telegram_clients VALUES (1,'a'), (2,'b')")
        with Operations.context(MigrationContext.configure(db)):
            migration.upgrade()
        proxy = db.execute(sa.text("SELECT * FROM telegram_proxies")).mappings().one()
        assert proxy["host"] == "example.test"
        assert get_delivery_secret_store().decrypt(proxy["encrypted_password"]) == "test-secret"
        assert db.execute(sa.text("SELECT DISTINCT proxy_id FROM telegram_clients")).scalars().all() == [proxy["id"]]
