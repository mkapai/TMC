import asyncio
from datetime import datetime, timedelta
import re
import subprocess
import sys
from html import unescape
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from imageio_ffmpeg import get_ffmpeg_exe
from fastapi import FastAPI
from sqlalchemy import select

from api.routes import categories, messages
from config import Config
from database import get_db
from filters import KeywordFilter, RegexReplacer
from models import CategoryShare, Keyword, MessageCategory, MessageResource, QueuedMessage, ReplaceRule
from services import resource_cache_service
from services.business_services import ForwardRuleService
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
async def test_rule_defaults_and_bulk_membership(session_factory):
    app = FastAPI()
    app.include_router(categories.router, prefix="/categories")
    app.include_router(messages.router, prefix="/messages")
    service = MessageQueueService()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        a, b = [(await client.post("/categories", json={"name": name})).json()["id"] for name in ("A", "B")]
        rule = await ForwardRuleService.create_rule("collect", "-100", "source", default_category_ids=[a, b])
        assert [c.id for c in rule.default_categories] == [a, b]
        first = await service.enqueue(rule, SimpleNamespace(id=1), "first", None)
        await ForwardRuleService.update_rule(rule.id, default_category_ids=[b])
        second = await service.enqueue(rule, SimpleNamespace(id=2), "second", None)

        async def membership(message_id):
            row = (await client.get(f"/messages/{message_id}")).json()["message"]
            return [c["id"] for c in row["categories"]]

        assert await membership(first) == [a, b]
        assert await membership(second) == [b]
        url = "/categories/bulk/memberships"
        for mode, ids, expected in [("remove", [b], [[a], []]), ("add", [b], [[a, b], [b]]),
                                    ("replace", [a], [[a], [a]]), ("replace", [], [[], []])]:
            result = await client.put(url, json={"message_ids": [first, second], "mode": mode, "category_ids": ids})
            assert result.status_code == 200
            assert [await membership(first), await membership(second)] == expected
        result = await client.put(url, json={"message_ids": [first, 99999], "category_ids": [b]})
        assert result.status_code == 404
        await service.enqueue(rule, SimpleNamespace(id=1), "edited", None, is_edited=True)
        assert await membership(first) == []


@pytest.mark.asyncio
async def test_existing_share_has_short_url_and_revokes_both_links(session_factory, monkeypatch):
    app = FastAPI()
    app.include_router(categories.router, prefix="/api/categories")
    app.include_router(categories.public, prefix=categories.SHARE_PREFIX)
    app.include_router(categories.public, prefix="/public/categories")
    monkeypatch.setattr(Config, "PUBLIC_BASE_URL", "https://test")
    token = "ab_CD-0123456789" + "x" * 27
    async with session_factory() as db:
        category = MessageCategory(name="News", share_token=token, share=CategoryShare(code="58321074"))
        db.add(category)
        await db.commit()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
        share = f"/api/categories/{category.id}/share"
        legacy = f"/public/categories/{token}"
        url = (await client.get("/api/categories")).json()[0]["url"]
        assert url == "https://test/s/58321074"
        assert (await client.post(share)).json()["url"] == url
        assert (await client.get(legacy)).status_code == 200
        assert (await client.get(url)).status_code == 200
        assert (await client.get("/s/1")).status_code == 404
        assert (await client.get("/s/video-worker.js")).status_code == 200
        await client.delete(share)
        codes = iter(["58321074", "7380215", "7380215", "974028"])
        monkeypatch.setattr(categories, "random_share_code", lambda digits: next(codes))
        renewed = (await client.post(share)).json()["url"]
        assert renewed == "https://test/s/7380215"
        assert (await client.get(renewed)).status_code == 200
        assert (await client.get(legacy)).status_code == 404
        assert (await client.get(url)).status_code == 404
        await client.delete(f"/api/categories/{category.id}")
        new_id = (await client.post("/api/categories", json={"name": "New"})).json()["id"]
        assert (await client.post(f"/api/categories/{new_id}/share")).json()["url"] == "https://test/s/974028"
        assert (await client.get(renewed)).status_code == 404


@pytest.mark.asyncio
async def test_share_code_options(session_factory, monkeypatch):
    app = FastAPI()
    app.include_router(categories.router, prefix="/api/categories")
    app.include_router(categories.public, prefix=categories.SHARE_PREFIX)
    monkeypatch.setattr(Config, "PUBLIC_BASE_URL", "")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        category = (await client.post("/api/categories", json={"name": "News"})).json()
        share = f"/api/categories/{category['id']}/share"
        for digits in (6, 7, 8):
            url = (await client.post(share, json={"digits": digits})).json()["url"]
            assert re.fullmatch(r"/s/[1-9][0-9]{%d}" % (digits - 1), url)
            assert (await client.get(url)).status_code == 200
            await client.delete(share)
        for invalid in ({"digits": 5}, {"digits": 9}, {"code": "12345"}, {"code": "123456789"},
                        {"code": "12345x"}, {"digits": 6, "code": "012345"}):
            assert (await client.post(share, json=invalid)).status_code == 422
        custom = {"code": "012345"}
        assert (await client.post(share, json=custom)).json()["url"] == "/s/012345"
        assert (await client.get("/s/012345")).status_code == 200
        await client.delete(share)
        assert (await client.post(share, json=custom)).status_code == 409
        assert (await client.get("/s/012345")).status_code == 404


@pytest.mark.asyncio
async def test_shared_membership_and_attachment_access(session_factory, tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(categories.router, prefix="/api/categories")
    app.include_router(categories.public, prefix=categories.SHARE_PREFIX)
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
        assert re.fullmatch(r"/s/[1-9][0-9]{5,7}", url)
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
        image_url = f"{media_url}?v=123"
        assert f'href="{image_url}"' in page and f'data-src="{image_url}"' in page
        image = await client.get(image_url)
        assert image.content == b"photo"
        assert image.headers["cache-control"] == "private, max-age=86400, immutable"
        conditional = {"If-None-Match": image.headers["etag"]}
        cached = await client.get(image_url, headers=conditional)
        assert cached.status_code == 304 and cached.content == b""
        assert (await client.get(media_url)).content == b"photo"
        assert (await client.get(media_url + "?v=outdated")).status_code == 404
        await client.put(memberships, json={"category_ids": [second["id"]]})
        assert (await client.get(image_url, headers=conditional)).status_code == 404
        assert (await client.get(media_url)).status_code == 404
        assert "暂无消息" in (await client.get(url)).text
        await client.delete(share)
        assert (await client.get(url)).status_code == 404


@pytest.mark.asyncio
async def test_public_preview_lightbox_mixed_media_and_pagination(session_factory, tmp_path, monkeypatch):
    app = FastAPI()
    app.include_router(categories.router, prefix="/api/categories")
    app.include_router(categories.public, prefix=categories.SHARE_PREFIX)

    async def session():
        async with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = session
    monkeypatch.setattr(Config, "PUBLIC_BASE_URL", "")
    monkeypatch.setattr(Config, "RESOURCE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(resource_cache_service, "_resource_cache", None)

    async with session_factory() as db:
        row = QueuedMessage(rule_name="collect", source_chat_id="-100", client_id="client",
                            source_message_id=10, status="pending_review", processed_text="混合媒体测试")
        db.add(row)
        await db.flush()
        img_path = tmp_path / "shot.png"
        img_path.write_bytes(b"png")
        vid_path = tmp_path / "clip.mp4"
        subprocess.run([get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=blue:s=64x48:d=1", "-c:v", "mpeg4", str(vid_path)], check=True)
        video_bytes = vid_path.read_bytes()
        doc_path = tmp_path / "notes.pdf"
        doc_path.write_bytes(b"pdf")
        img = MessageResource(message_id=row.id, public_token="t-img", file_name=img_path.name,
                              storage_path=str(img_path), mime_type="image/png", file_size=3, sha256="a1")
        vid = MessageResource(message_id=row.id, public_token="t-vid", file_name=vid_path.name,
                              storage_path=str(vid_path), mime_type="application/octet-stream", file_size=2048, sha256="a2")
        doc = MessageResource(message_id=row.id, public_token="t-doc", file_name=doc_path.name,
                              storage_path=str(doc_path), mime_type="application/pdf", file_size=1536, sha256="a3")
        duplicate = MessageResource(message_id=row.id, public_token="t-copy", file_name="copy.png",
                                    storage_path=str(img_path), mime_type="image/png", file_size=3, sha256="a1")
        db.add_all([img, vid, doc, duplicate])
        await db.commit()
        msg_id, vid_id = row.id, vid.id

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        cat = (await client.post("/api/categories", json={"name": "Media"})).json()
        await client.put(f"/api/categories/messages/{msg_id}", json={"category_ids": [cat["id"]]})
        url = (await client.post(f"/api/categories/{cat['id']}/share")).json()["url"]

        html_text = (await client.get(url)).text
        assert 'id="lightbox"' in html_text
        assert '<div class="album n2">' in html_text
        assert html_text.count('data-kind="image"') == 1
        assert 'data-kind="video"' in html_text
        assert '<video controls' not in html_text
        assert '<div class="attachments"><a class="document"' in html_text
        assert "1.5 KB" in html_text

        video_url = f"{url}/media/{vid_id}?v=a2"
        assert f'href="{video_url}"' in html_text and f'data-src="{video_url}"' in html_text
        vid_resp = await client.get(video_url)
        assert vid_resp.status_code == 200
        assert vid_resp.headers["content-type"].startswith("video/mp4")
        assert vid_resp.headers["content-disposition"].startswith("inline")
        policy = "private, max-age=86400, immutable"
        assert vid_resp.headers["cache-control"] == policy
        monkeypatch.setattr(categories, "VIDEO_PART_BYTES", len(video_bytes) - 2)
        for index, expected in enumerate([video_bytes[:-2], video_bytes[-2:]]):
            part_url = f"{video_url}&part={index}"
            part = await client.get(part_url)
            assert part.status_code == 200 and part.content == expected
            assert part.headers["x-video-size"] == str(len(video_bytes))
            assert part.headers["cache-control"] == policy
            assert (await client.get(part_url, headers={"If-None-Match": part.headers["etag"]})).status_code == 304
        assert (await client.get(video_url + "&part=2")).status_code == 416
        assert f'data-poster="{video_url}&amp;poster=1"' in html_text
        poster_url = video_url + "&poster=1"
        poster = await client.get(poster_url)
        assert poster.status_code == 200 and poster.headers["content-type"] == "image/jpeg"
        assert poster.content.startswith(b"\xff\xd8") and float(poster.headers["x-video-duration"]) == 1
        assert poster.headers["cache-control"] == policy and poster.headers["etag"] != vid_resp.headers["etag"]
        assert (await client.get(poster_url, headers={"If-None-Match": poster.headers["etag"]})).status_code == 304
        partial = await client.get(video_url, headers={"Range": "bytes=0-1"})
        assert partial.status_code == 206 and partial.content == video_bytes[:2]
        assert partial.headers["cache-control"] == policy
        cached = await client.get(video_url, headers={"If-None-Match": vid_resp.headers["etag"]})
        assert cached.status_code == 304 and not cached.content
        assert (await client.get(f"{url}/media/{vid_id}?v=old")).status_code == 404
        legacy = await client.get(f"{url}/media/{vid_id}")
        assert legacy.content == video_bytes and legacy.headers["cache-control"] == "private, no-cache"

        paged_html = (await client.get(url, params={"before": msg_id + 1})).text
        assert "返回最新消息" in paged_html


@pytest.mark.asyncio
async def test_edit_message_time_reorders_public_preview(session_factory):
    app = FastAPI()
    app.include_router(messages.router, prefix="/messages")
    app.include_router(categories.public, prefix="/public/categories")
    async with session_factory() as db:
        category = MessageCategory(name="News", share_token="edit-time", share=CategoryShare(code="38405726"))
        rows = [QueuedMessage(rule_name="rule", client_id="c", source_chat_id="1", source_message_id=i,
                              source_created_at=datetime(2026, 1, i), categories=[category],
                              status="pending_review") for i in (1, 2)]
        db.add_all(rows)
        await db.commit()
        first, second = [row.id for row in rows]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        path = f"/messages/{first}"
        changed = "2026-01-03T09:10:11"
        result = await client.post(f"{path}/edit", data={"text": "edited", "target_ids": "[]",
                                                        "source_created_at": changed})
        assert result.status_code == 200
        assert (await client.patch(path, json={"text": "text only", "target_ids": []})).status_code == 200
        assert (await client.get(path)).json()["message"]["source_created_at"] == changed
        preview = (await client.get("/public/categories/edit-time")).text
        assert f'datetime="{changed}"' in preview
        assert preview.index(f'<article id="post-{second}"') < preview.index(f'<article id="post-{first}"')


@pytest.mark.asyncio
async def test_public_pages_show_twenty_distinct_messages(session_factory):
    app = FastAPI()
    app.include_router(categories.public, prefix=categories.SHARE_PREFIX)
    app.include_router(categories.public, prefix="/public/categories")
    async with session_factory() as db:
        category = MessageCategory(name="Public", share_token="paged", share=CategoryShare(code="692305871"))
        rows = [QueuedMessage(rule_name="rule", client_id="c", source_chat_id="1", source_message_id=i,
                              status="pending_review", categories=[category]) for i in range(41)]
        start = datetime(2026, 1, 1)
        for i, row in enumerate(rows):
            # Backfill out of order, including ties and a missing Telegram timestamp.
            row.created_at = start + timedelta(days=30)
            row.source_created_at = start + timedelta(days=(41 - i) // 2) if i else None
        db.add_all(rows)
        await db.commit()
        expected = sorted(rows, key=lambda row: (row.source_created_at or row.created_at, row.id), reverse=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        url = "/public/categories/paged"
        seen = []
        for number, size in enumerate([20, 20, 1], start=1):
            content = (await client.get(url)).text
            ids = re.findall(r'<article id="post-(\d+)"', content)
            assert len(ids) == size and f"第 {number} / 3 页" in content
            offset = (number - 1) * 20
            assert ids == [str(row.id) for row in reversed(expected[offset:offset + 20])]
            assert ("上一页</a>" in content) == (number > 1)
            seen.extend(ids)
            next_link = re.search(r'<a href="([^"]+)">下一页</a>', content)
            if number < 3:
                url = unescape(next_link.group(1))
            else:
                assert next_link is None
        assert len(set(seen)) == 41
        oldest = expected[-1]
        linked = await client.get("/public/categories/paged", params={"before": oldest.id + 1})
        assert re.findall(r'<article id="post-(\d+)"', linked.text) == [str(oldest.id)]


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
