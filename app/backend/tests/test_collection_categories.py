import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from api.routes import categories, messages
from config import Config
from database import get_db
from filters import KeywordFilter, RegexReplacer
from models import Keyword, MessageResource, QueuedMessage, ReplaceRule
from services import resource_cache_service
from services.message_queue_service import MessageQueueError, MessageQueueService


def test_keyword_precedence_and_ordered_replacements():
    allowed = Keyword(keyword="SALE", is_regex=True, case_sensitive=True, is_exclude=False)
    denied = Keyword(keyword="spam", is_regex=False, case_sensitive=False, is_exclude=True)
    check = KeywordFilter().should_forward
    assert check("SALE", [allowed, denied])
    assert not check("SALE SPAM", [allowed, denied])
    assert not check("sale", [allowed, denied])
    assert not check("", [allowed, denied])
    rules = [
        ReplaceRule(id=3, priority=2, pattern=".", replacement="", is_regex=False, is_active=True),
        ReplaceRule(id=2, priority=1, pattern=r"item(\d+)", replacement=r"#\1.", is_regex=True, is_active=True),
    ]
    assert RegexReplacer().apply_replacements("item12", rules) == "#12"


@pytest.mark.asyncio
async def test_shared_membership_and_attachment_access(session_factory, tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(categories.router, prefix="/api/categories")
    app.include_router(categories.public, prefix="/public/categories")
    app.include_router(messages.router, prefix="/api/messages")

    async def session():
        async with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = session
    monkeypatch.setattr(Config, "PUBLIC_BASE_URL", "")
    monkeypatch.setattr(Config, "RESOURCE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(resource_cache_service, "_resource_cache", None)
    async with session_factory() as db:
        row = QueuedMessage(rule_name="collect", source_chat_id="-100", client_id="client",
                            source_message_id=1, status="pending_review", processed_text="**Hello** <script> 😀 https://example.org")
        db.add(row)
        await db.flush()
        path = tmp_path / "photo.jpg"
        path.write_bytes(b"photo")
        resource = MessageResource(message_id=row.id, public_token="test", file_name=path.name,
                                   storage_path=str(path), mime_type="image/jpeg", sha256="123")
        db.add(resource)
        await db.commit()
        msg_id, resource_id = row.id, resource.id

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        first, second = [(await client.post("/api/categories", json={"name": name})).json() for name in ("News", "Photos")]
        assert first["url"] is None
        memberships = f"/api/categories/messages/{msg_id}"
        await client.put(memberships, json={"category_ids": [first["id"], second["id"]]})
        result = (await client.get("/api/messages", params={
            "category_id": second["id"], "source_chat_id": "-100", "client_id": "client", "search": "ell",
        })).json()
        assert len(result["messages"]) == 1
        assert len(result["messages"][0]["categories"]) == 2
        share = f"/api/categories/{first['id']}/share"
        url = (await client.post(share)).json()["url"]
        media_url = f"{url}/media/{resource_id}"
        page = (await client.get(url)).text
        assert "&lt;script&gt;" in page and "<strong>Hello</strong>" in page and media_url in page
        assert '<span class="avatar">N</span>' in page
        profile = {"name": "News", "display_name": "每日 & 速报", "avatar_url": "https://example.org/avatar.png"}
        updated = await client.put(f"/api/categories/{first['id']}", json=profile)
        assert updated.json()["url"] == url
        assert updated.json() in (await client.get("/api/categories")).json()
        page = (await client.get(url)).text
        assert "<title>每日 &amp; 速报</title>" in page and "<strong>每日 &amp; 速报</strong>" in page
        assert page.count('src="https://example.org/avatar.png"') == 2
        cleared = await client.put(f"/api/categories/{first['id']}", json={"name": "News"})
        assert cleared.json()["avatar_url"] is None
        assert "<title>News</title>" in (await client.get(url)).text
        assert (await client.get(media_url)).content == b"photo"
        await client.put(memberships, json={"category_ids": [second["id"]]})
        assert (await client.get(media_url)).status_code == 404
        assert "暂无消息" in (await client.get(url)).text
        await client.delete(share)
        assert (await client.get(url)).status_code == 404


@pytest.mark.asyncio
async def test_retry_media_after_rule_removal_preserves_edits(session_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "RESOURCE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(resource_cache_service, "_resource_cache", None)
    msg = SimpleNamespace(id=4, grouped_id=None, media=object(), file=None)
    client = SimpleNamespace(get_messages=AsyncMock(return_value=msg), download_media=AsyncMock(side_effect=OSError("offline")))
    wrapper = SimpleNamespace(client=client, connected=True, loop=asyncio.get_running_loop())
    monkeypatch.setitem(sys.modules, "telegram_client_manager",
                        SimpleNamespace(multi_client_manager=SimpleNamespace(get_client=lambda _: wrapper)))
    async with session_factory() as db:
        row = QueuedMessage(rule_name="removed", source_chat_id="-100", client_id="client",
                            source_message_id=4, status="ingest_failed", processed_text="edited")
        db.add(row)
        await db.commit()
        message_id = row.id
    service = MessageQueueService()
    with pytest.raises(MessageQueueError, match="offline"):
        await service.retry(message_id)

    async def download(message, file):
        from pathlib import Path
        Path(file).write_bytes(b"image")
        return file

    client.download_media.side_effect = download
    await service.retry(message_id)
    async with session_factory() as db:
        row = await db.get(QueuedMessage, message_id)
        assert (row.status, row.processed_text, row.error_message) == ("pending_review", "edited", None)
        assert await db.scalar(select(MessageResource.id).where(MessageResource.message_id == message_id))
