"""Private category management and read-only shared channel previews."""
import asyncio
import mimetypes
import re
import secrets
import subprocess
from functools import lru_cache
from html import escape
from pathlib import Path
from string import Template
from typing import Literal

from imageio_ffmpeg import get_ffmpeg_exe

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from telethon.extensions import html, markdown
from telethon.helpers import add_surrogate, del_surrogate
from telethon.tl.types import MessageEntityTextUrl

from config import Config
from database import get_db
from models import CategoryShare, MessageCategory, MessageResource, QueuedMessage, message_category_members, rule_default_categories
from services.business_services import resolve_categories
from services.resource_cache_service import get_resource_cache, image_content_key

router = APIRouter()
public = APIRouter()
SHARE_PREFIX = "/s"
template = Template((Path(__file__).with_name("category_preview.html")).read_text(encoding="utf8"))
PREVIEW_PAGE_SIZE = 20
VIDEO_PART_BYTES = 1024 * 1024
poster_slots = asyncio.Semaphore(2)


class CategorySettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=100)
    avatar_url: HttpUrl | None = None


class ShareSettings(BaseModel):
    digits: Literal[6, 7, 8] | None = None
    code: str | None = Field(default=None, pattern=r"^[0-9]{6,8}$")


class Membership(BaseModel):
    category_ids: list[int]


class BulkMembership(Membership):
    message_ids: list[int] = Field(min_length=1)
    mode: Literal["add", "remove", "replace"] = "replace"


def random_share_code(digits: int | None = None) -> str:
    digits = digits or 6 + secrets.randbelow(3)
    start = 10 ** (digits - 1)
    return str(start + secrets.randbelow(9 * start))


def share_path(category: MessageCategory) -> str:
    return f"{SHARE_PREFIX}/{category.share.code}"


def serialize(category):
    path = share_path(category) if category.share else None
    return {"id": category.id, "name": category.name, "display_name": category.display_name,
            "avatar_url": category.avatar_url,
            "url": f"{Config.PUBLIC_BASE_URL or ''}{path}" if path else None}


@router.get("")
async def categories(db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(MessageCategory).order_by(MessageCategory.name))
    return [serialize(category) for category in rows]


async def save_category(category: MessageCategory, payload: CategorySettings, db: AsyncSession):
    category.name = payload.name
    category.display_name = payload.display_name or None
    category.avatar_url = str(payload.avatar_url) if payload.avatar_url else None
    db.add(category)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "分类已存在") from exc
    return serialize(category)


@router.post("")
async def create_category(payload: CategorySettings, db: AsyncSession = Depends(get_db)):
    return await save_category(MessageCategory(share=None), payload, db)


@router.put("/{category_id}")
async def edit_category(category_id: int, payload: CategorySettings, db: AsyncSession = Depends(get_db)):
    category = await db.get(MessageCategory, category_id)
    if not category:
        raise HTTPException(404, "分类不存在")
    return await save_category(category, payload, db)


@router.put("/messages/{message_id}")
async def assign_categories(message_id: int, payload: Membership, db: AsyncSession = Depends(get_db)):
    return await assign_bulk(BulkMembership(message_ids=[message_id], category_ids=payload.category_ids), db)


@router.put("/bulk/memberships")
async def assign_bulk(payload: BulkMembership, db: AsyncSession = Depends(get_db)):
    ids = set(payload.message_ids)
    rows = list(await db.scalars(select(QueuedMessage).where(QueuedMessage.id.in_(ids))
                                .options(selectinload(QueuedMessage.categories))))
    if len(rows) != len(ids):
        raise HTTPException(404, "消息不存在")
    try:
        selected = set(await resolve_categories(db, payload.category_ids))
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    for row in rows:
        if payload.mode == "replace":
            row.categories = list(selected)
        elif payload.mode == "add":
            row.categories = list(set(row.categories) | selected)
        else:
            row.categories = list(set(row.categories) - selected)
    await db.commit()
    return {"success": True}


@router.post("/{category_id}/share")
async def share(category_id: int, payload: ShareSettings | None = None, db: AsyncSession = Depends(get_db)):
    settings = payload or ShareSettings()
    if settings.code and settings.digits:
        raise HTTPException(422, "请在指定随机位数和自定义号码中选择一种方式")
    for _ in range(5):
        category = await db.get(MessageCategory, category_id)
        if not category:
            raise HTTPException(404, "分类不存在")
        if category.share:
            return serialize(category)
        category.share = CategoryShare(code=settings.code or random_share_code(settings.digits))
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            if settings.code:
                raise HTTPException(409, "该号码已使用，请更换号码") from exc
            continue
        return serialize(category)
    raise HTTPException(503, "生成外链失败，请重试")


@router.delete("/{category_id}/share")
async def unshare(category_id: int, db: AsyncSession = Depends(get_db)):
    category = await db.get(MessageCategory, category_id)
    if not category:
        raise HTTPException(404, "分类不存在")
    category.share = None
    category.share_token = None
    await db.commit()
    return {"success": True}


@router.delete("/{category_id}")
async def remove(category_id: int, db: AsyncSession = Depends(get_db)):
    await db.execute(update(CategoryShare).where(CategoryShare.category_id == category_id).values(category_id=None))
    await db.execute(delete(rule_default_categories).where(rule_default_categories.c.category_id == category_id))
    await db.execute(delete(message_category_members).where(message_category_members.c.category_id == category_id))
    await db.execute(delete(MessageCategory).where(MessageCategory.id == category_id))
    await db.commit()
    return {"success": True}


INLINE_MEDIA_TYPES = {
    "image/png", "image/jpeg", "image/webp", "image/gif", "image/avif", "image/bmp",
    "video/mp4", "video/webm", "video/quicktime", "video/ogg",
}


def _resolved_mime(item: MessageResource) -> str:
    mime = (item.mime_type or "").lower().strip()
    if not mime or mime == "application/octet-stream":
        guessed, _ = mimetypes.guess_type(item.file_name or "")
        if guessed:
            return guessed.lower()
    return mime or "application/octet-stream"


def _media_kind(item: MessageResource) -> str:
    mime = _resolved_mime(item)
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    return "document"


def _format_size(size: int | None) -> str:
    if not size or size <= 0:
        return ""
    units = ("B", "KB", "MB", "GB")
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def visible(category_id):
    return (QueuedMessage.categories.any(MessageCategory.id == category_id),
            QueuedMessage.status.notin_(["ingest_failed", "ingesting", "rejected"]))


def render_text(text):
    plain, entities = markdown.parse(text or "")
    entities = [e for e in entities if not isinstance(e, MessageEntityTextUrl)
                or e.url.lower().startswith(("https://", "http://", "mailto:"))]
    # Telethon offsets use UTF-16 code units, including emoji before a link.
    for link in re.finditer(r'https?://[^\s<>"]+', add_surrogate(plain)):
        if not any(e.offset < link.end() and e.offset + e.length > link.start() for e in entities):
            entities.append(MessageEntityTextUrl(link.start(), len(link.group()), del_surrogate(link.group())))
    return html.unparse(plain, entities)


def render_post(msg, category_name, avatar, base):
    media_tiles = []
    doc_items = []
    seen_images = set()
    for item in msg.resources:
        image_key = image_content_key(item.file_name, item.mime_type, item.sha256)
        if image_key:
            if image_key in seen_images:
                continue
            seen_images.add(image_key)
        url = f"{base}/media/{item.id}"
        name = escape(item.file_name)
        kind = _media_kind(item)
        if kind in ("image", "video"):
            url = f"{url}?v={item.sha256}"
        if kind == "image":
            media_tiles.append(
                f'<a class="media-tile is-image" href="{url}" target="_blank" rel="noopener noreferrer" '
                f'data-kind="image" data-src="{url}" data-name="{name}">'
                f'<img alt="{name}"></a>'
            )
        elif kind == "video":
            media_tiles.append(
                f'<a class="media-tile is-video" href="{url}" target="_blank" rel="noopener noreferrer" '
                f'data-kind="video" data-src="{url}" data-name="{name}">'
                f'<img data-poster="{url}&amp;poster=1" alt="{name}">'
                f'<span class="play-badge" aria-hidden="true"></span>'
                f'<span class="video-meta">视频</span></a>'
            )
        else:
            size_text = _format_size(item.file_size)
            size_badge = f'<span class="doc-size">{escape(size_text)}</span>' if size_text else ""
            doc_items.append(
                f'<a class="document" href="{url}" download="{name}">'
                f'<span class="doc-icon" aria-hidden="true">📄</span>'
                f'<span class="doc-name">{name}</span>{size_badge}</a>'
            )
    media = f'<div class="album n{min(len(media_tiles), 9)}">{"".join(media_tiles)}</div>' if media_tiles else ""
    attachments = f'<div class="attachments">{"".join(doc_items)}</div>' if doc_items else ""
    caption_html = render_text(msg.processed_text)
    caption = f'<div class="caption">{caption_html}</div>' if caption_html else ""
    stamp = msg.source_created_at or msg.created_at
    return (f'<article id="post-{msg.id}">{avatar}'
            f'<section><strong>{escape(category_name)}</strong>{media}{attachments}{caption}'
            f'<footer><a href="{base}?before={msg.id + 1}#post-{msg.id}">'
            f'<time datetime="{stamp.isoformat()}">{stamp:%Y-%m-%d %H:%M}</time></a></footer>'
            f'</section></article>')


async def shared_category(token, db):
    if re.fullmatch(r"[0-9]{6,10}", token):
        category = await db.scalar(select(MessageCategory).join(CategoryShare).where(CategoryShare.code == token))
    else:
        category = await db.scalar(select(MessageCategory).where(MessageCategory.share_token == token))
    if not category or not category.share:
        raise HTTPException(404, "外链不存在或已关闭")
    return category


@public.get("/video-worker.js")
async def video_worker():
    return FileResponse(Path(__file__).with_name("category_video_worker.js"),
                        media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@public.get("/{token}", response_class=HTMLResponse)
async def preview(token: str, before: int | None = Query(None, gt=0), page: int = Query(1, ge=1),
                  snapshot: int | None = Query(None, gt=0), db: AsyncSession = Depends(get_db)):
    category = await shared_category(token, db)
    query = select(QueuedMessage).where(*visible(category.id))
    message_time = func.coalesce(QueuedMessage.source_created_at, QueuedMessage.created_at)
    if before:
        # Timestamp links use before=post_id+1 and should end at the linked post.
        cutoff = await db.scalar(query.with_only_columns(message_time).where(QueuedMessage.id == before - 1))
        if cutoff is not None:
            query = query.where(tuple_(message_time, QueuedMessage.id) <= (cutoff, before - 1))
        else:
            query = query.where(QueuedMessage.id < before)
    if snapshot:
        query = query.where(QueuedMessage.id <= snapshot)
    total, max_id = (await db.execute(query.with_only_columns(func.count(QueuedMessage.id),
                                                             func.max(QueuedMessage.id)))).one()
    pages = max(1, (total + PREVIEW_PAGE_SIZE - 1) // PREVIEW_PAGE_SIZE)
    page = min(page, pages)
    rows = list(await db.scalars(query.options(selectinload(QueuedMessage.resources))
                                 .order_by(message_time.desc(), QueuedMessage.id.desc()).offset((page - 1) * PREVIEW_PAGE_SIZE)
                                 .limit(PREVIEW_PAGE_SIZE)))
    base = share_path(category)
    # Keep the current window stable if new messages arrive while paging.
    page_url = f"{base}?snapshot={snapshot or max_id}&amp;" if max_id else f"{base}?"
    if before:
        page_url += f"before={before}&amp;"
    page_url += "page="
    navigation = []
    if page > 1:
        navigation.append(f'<a href="{page_url}{page - 1}">上一页</a>')
    if pages > 1:
        navigation.append(f'<span>第 {page} / {pages} 页</span>')
    if page < pages:
        navigation.append(f'<a href="{page_url}{page + 1}">下一页</a>')
    if before or page > 1:
        navigation.append(f'<a href="{base}">返回最新消息</a>')
    name = category.display_name or category.name
    avatar = f'<span class="avatar">{escape(name[0])}</span>'
    if category.avatar_url:
        avatar = f'<img class="avatar" src="{escape(category.avatar_url)}" data-initial="{escape(name[0])}" alt="">'
    posts = "".join(render_post(row, name, avatar, base) for row in reversed(rows))
    pager = '<nav aria-label="消息分页">' + "".join(navigation) + "</nav>" if navigation else ""
    content = template.substitute(name=escape(name), avatar=avatar, base=base,
                                  pager=pager, posts=posts or '<p class="empty">暂无消息</p>')
    return HTMLResponse(content, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@lru_cache(maxsize=128)
def render_video_poster(path: Path, version: str) -> tuple[bytes, str]:
    # Include the content version in the cache key even if the path stays the same.
    result = subprocess.run([
        get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe",
        "-format_whitelist", "mov,matroska,webm,ogg,avi,mpeg,mpegts,asf,flv",
        "-threads", "1", "-i", str(path), "-map", "0:V:0", "-frames:v", "1",
        "-vf", "scale=640:480:force_original_aspect_ratio=decrease", "-threads", "1",
        "-c:v", "mjpeg", "-f", "image2pipe", "pipe:1",
    ], capture_output=True, timeout=15, check=True)
    if not result.stdout:
        raise ValueError("视频没有可用的预览帧")
    duration = re.search(rb"Duration:\s*(\d+):(\d+):([\d.]+)", result.stderr)
    seconds = ""
    if duration:
        hours, minutes, secs = duration.groups()
        seconds = str(int(hours) * 3600 + int(minutes) * 60 + float(secs))
    return result.stdout, seconds


@public.get("/{token}/media/{resource_id}")
async def media(token: str, resource_id: int, request: Request, v: str | None = None,
                poster: bool = False, part: int | None = Query(None, ge=0),
                db: AsyncSession = Depends(get_db)):
    category = await shared_category(token, db)
    item = await db.scalar(select(MessageResource).join(QueuedMessage)
                           .where(MessageResource.id == resource_id, *visible(category.id)))
    if not item:
        raise HTTPException(404, "附件不存在")
    path = Path(item.storage_path).resolve()
    if get_resource_cache().root not in path.parents or not path.is_file():
        raise HTTPException(404, "附件不存在")
    mime = _resolved_mime(item)
    inline = mime in INLINE_MEDIA_TYPES
    if poster and not mime.startswith("video/"):
        raise HTTPException(404, "视频预览不存在")
    if part is not None and (poster or not inline or not mime.startswith("video/") or not v):
        raise HTTPException(404, "视频分片不存在")
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
               "Content-Security-Policy": "sandbox"}
    if inline or poster:
        if v is not None and v != item.sha256:
            raise HTTPException(404, "媒体版本不存在")
        etag = f'"poster-1-{item.sha256}"' if poster else f'"{item.sha256}"'
        if part is not None:
            etag = f'"part1-{item.sha256}-{part}"'
        headers["ETag"] = etag
        headers["Cache-Control"] = "private, max-age=86400, immutable" if v else "private, no-cache"
        validators = request.headers.get("if-none-match", "").split(",")
        if any(tag.strip().removeprefix("W/") in (etag, "*") for tag in validators):
            return Response(status_code=304, headers=headers)
    if part is not None:
        # A complete 200 response for each part can use the normal private HTTP cache.
        size = path.stat().st_size
        offset = part * VIDEO_PART_BYTES
        if offset >= size:
            raise HTTPException(416, "视频分片超出范围")

        def read_part():
            with path.open("rb") as source:
                source.seek(offset)
                return source.read(VIDEO_PART_BYTES)

        headers["X-Video-Size"] = str(size)
        return Response(await asyncio.to_thread(read_part), media_type=mime, headers=headers)
    if poster:
        try:
            async with poster_slots:
                jpeg, duration = await asyncio.to_thread(render_video_poster, path, item.sha256)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            raise HTTPException(422, "无法生成视频预览")
        if duration:
            headers["X-Video-Duration"] = duration
        return Response(jpeg, media_type="image/jpeg", headers=headers)
    return FileResponse(path, media_type=mime, filename=item.file_name,
                        content_disposition_type="inline" if inline else "attachment",
                        headers=headers)
