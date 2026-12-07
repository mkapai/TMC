import hashlib
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.routes.messages import preview_message_resource
from api.routes.public_resources import _resolve_resource
from config import Config
from models import MessageResource, QueuedMessage, get_local_now
from services import resource_cache_service as cache_module
from services.message_queue_service import MessageQueueService
from services.resource_cache_service import ResourceCacheError, ResourceCacheService


def queued_message():
    return QueuedMessage(
        rule_name="rule",
        client_id="account-a",
        source_chat_id="-1001",
        source_message_id=42,
        message_type="document",
        delivery_mode="manual",
        status="ingesting",
    )


class DownloadClient:
    async def download_media(self, _message, file):
        Path(file).write_bytes(b"cached-resource")
        return file


@pytest.mark.asyncio
async def test_resource_cache_public_lookup_capacity_and_delete(
    session_factory, tmp_path, monkeypatch
):
    monkeypatch.setattr(Config, "RESOURCE_CACHE_DIR", str(tmp_path / "resources"))
    monkeypatch.setattr(Config, "RESOURCE_CACHE_MAX_GB", 1)
    monkeypatch.setattr(Config, "PUBLIC_RESOURCE_TTL_DAYS", 7)
    cache = ResourceCacheService()
    monkeypatch.setattr(cache_module, "_resource_cache", cache)

    async with session_factory() as db:
        message = queued_message()
        db.add(message)
        await db.flush()
        telegram = SimpleNamespace(
            media=object(),
            file=SimpleNamespace(
                size=len(b"cached-resource"),
                name="../unsafe?.bin",
                ext=".bin",
                mime_type="application/octet-stream",
            ),
        )
        resource = await cache.cache_telegram_media(db, message, telegram, DownloadClient())
        await db.commit()
        path = Path(resource.storage_path)
        token = resource.public_token
        filename = resource.file_name

    assert filename == "unsafe_.bin"
    assert len(token) == 64
    assert path.read_bytes() == b"cached-resource"
    assert resource.sha256 == hashlib.sha256(b"cached-resource").hexdigest()

    async with session_factory() as db:
        resolved, resolved_path = await _resolve_resource(token, filename, db)
        assert resolved.id == resource.id
        assert resolved_path == path.resolve()
        with pytest.raises(HTTPException) as invalid:
            await _resolve_resource(token, "../unsafe_.bin", db)
        assert invalid.value.status_code == 404

    async with session_factory() as db:
        expired_resource = await db.get(MessageResource, resource.id)
        expired_resource.created_at = get_local_now() - timedelta(days=8)
        await db.commit()
        with pytest.raises(HTTPException) as expired:
            await _resolve_resource(token, filename, db)
        assert expired.value.status_code == 404

        preview = await preview_message_resource(resource.id, db)
        assert Path(preview.path).resolve() == path.resolve()
        assert preview.headers["cache-control"] == "private, no-store"

    monkeypatch.setattr(Config, "RESOURCE_CACHE_MAX_GB", 0.000000001)
    async with session_factory() as db:
        with pytest.raises(ResourceCacheError, match="上限"):
            await cache.ensure_capacity(db, 1024)

    await MessageQueueService().delete(message.id)
    assert not path.exists()
    async with session_factory() as db:
        with pytest.raises(HTTPException) as deleted:
            await _resolve_resource(token, filename, db)
        assert deleted.value.status_code == 404


@pytest.mark.asyncio
async def test_resource_cache_downloads_every_media_group_item(
    session_factory, tmp_path, monkeypatch
):
    monkeypatch.setattr(Config, "RESOURCE_CACHE_DIR", str(tmp_path / "resources"))
    monkeypatch.setattr(Config, "RESOURCE_CACHE_MAX_GB", 1)
    cache = ResourceCacheService()
    telegram_messages = [
        SimpleNamespace(
            media=object(),
            file=SimpleNamespace(size=15, name="photo.jpg", ext=".jpg", mime_type="image/jpeg"),
        ),
        SimpleNamespace(
            media=object(),
            file=SimpleNamespace(size=15, name="video.mp4", ext=".mp4", mime_type="video/mp4"),
        ),
    ]

    async with session_factory() as db:
        message = queued_message()
        db.add(message)
        await db.flush()
        resources = await cache.cache_telegram_media_group(
            db, message, telegram_messages, DownloadClient()
        )
        await db.commit()

    assert [resource.file_name for resource in resources] == ["photo.jpg", "video.mp4"]
    assert all(Path(resource.storage_path).is_file() for resource in resources)
    assert Path(resources[0].storage_path).samefile(resources[1].storage_path)


@pytest.mark.asyncio
async def test_reuse_before_download_and_deduplicate_legacy_files(session_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "RESOURCE_CACHE_DIR", str(tmp_path))
    payload = b"cached-resource"
    monkeypatch.setattr(Config, "RESOURCE_CACHE_MAX_GB", len(payload) / 1024**3)
    cache = ResourceCacheService()
    monkeypatch.setattr(cache_module, "_resource_cache", cache)
    client = SimpleNamespace(download_media=AsyncMock(wraps=DownloadClient().download_media))
    telegram = SimpleNamespace(media=SimpleNamespace(document=SimpleNamespace(id=77)),
                               file=SimpleNamespace(size=len(payload), name="first.bin"))
    async with session_factory() as db:
        first, second = queued_message(), queued_message()
        second.source_message_id += 1
        db.add_all([first, second])
        await db.flush()
        original = await cache.cache_telegram_media(db, first, telegram, client)
        telegram.file.name = "second.bin"
        reused = await cache.cache_telegram_media(db, second, telegram, client)
        client.download_media.assert_awaited_once()
        assert Path(original.storage_path).samefile(reused.storage_path)
        assert await cache.current_size(db) == len(payload)

        legacy_path = tmp_path / "legacy.bin"
        legacy_path.write_bytes(payload)
        db.add(MessageResource(message_id=second.id, public_token="old-link", storage_path=str(legacy_path),
                               file_name="legacy.bin", sha256=original.sha256, file_size=len(payload)))
        await db.commit()
        assert await cache.current_size(db) == 2 * len(payload)
        assert await cache.deduplicate(db) == {"merged": 1, "removed_images": 0, "saved_bytes": len(payload), "skipped": 0}
        assert await cache.deduplicate(db) == {"merged": 0, "removed_images": 0, "saved_bytes": 0, "skipped": 0}
        assert await cache.current_size(db) == len(payload)
        await MessageQueueService().delete(first.id)
        for token, name in [(reused.public_token, "second.bin"), ("old-link", "legacy.bin")]:
            _, path = await _resolve_resource(token, name, db)
            assert path.read_bytes() == payload


@pytest.mark.asyncio
async def test_images_deduplicate_within_each_message(session_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "RESOURCE_CACHE_DIR", str(tmp_path))
    cache = ResourceCacheService()
    client = DownloadClient()
    async with session_factory() as db:
        one, two = queued_message(), queued_message()
        two.source_message_id += 1
        one.message_type = "album"
        db.add_all([one, two])
        await db.flush()
        album = [SimpleNamespace(media=SimpleNamespace(photo=SimpleNamespace(id=i)),
                                 file=SimpleNamespace(name=f"{i}.jpg", mime_type="image/jpeg"))
                 for i in (1, 2, 1)]
        first, = await cache.cache_telegram_media_group(db, one, album, client)
        other = await cache.cache_telegram_media(db, two, album[0], client)
        assert first.file_name == "1.jpg" and other.message_id == two.id
        payload = Path(first.storage_path).read_bytes()
        upload = SimpleNamespace(filename="renamed.jpg", content_type="image/jpeg",
                                 read=AsyncMock(side_effect=[payload, b""]))
        assert await cache.cache_uploaded_file(db, one, upload) is None
        legacy = tmp_path / "old.jpg"
        legacy.write_bytes(payload)
        db.add(MessageResource(message_id=one.id, public_token="old", storage_path=str(legacy),
                               file_name=legacy.name, file_size=len(payload), sha256=first.sha256))
        await db.commit()
        assert (await cache.deduplicate(db))["removed_images"] == 1
        assert not legacy.exists()
        await db.refresh(one)
        assert one.message_type == "photo"
        assert Path(first.storage_path).is_file() and Path(other.storage_path).is_file()
        assert (await cache.deduplicate(db))["removed_images"] == 0
