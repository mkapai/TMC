"""Private category management and read-only shared channel previews."""
import mimetypes
import re
import secrets
from html import escape
from pathlib import Path
from string import Template

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from telethon.extensions import html, markdown
from telethon.helpers import add_surrogate, del_surrogate
from telethon.tl.types import MessageEntityTextUrl

from config import Config
from database import get_db
from models import MessageCategory, MessageResource, QueuedMessage, message_category_members
from services.resource_cache_service import get_resource_cache

router = APIRouter()
public = APIRouter()
template = Template((Path(__file__).with_name("category_preview.html")).read_text(encoding="utf8"))


class CategorySettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    display_name: str | None = Field(default=None, max_length=100)
    avatar_url: HttpUrl | None = None


class Membership(BaseModel):
    category_ids: list[int]


def serialize(category):
    path = f"/public/categories/{category.share_token}" if category.share_token else None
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
    return await save_category(MessageCategory(), payload, db)


@router.put("/{category_id}")
async def edit_category(category_id: int, payload: CategorySettings, db: AsyncSession = Depends(get_db)):
    category = await db.get(MessageCategory, category_id)
    if not category:
        raise HTTPException(404, "分类不存在")
    return await save_category(category, payload, db)


@router.put("/messages/{message_id}")
async def assign_categories(message_id: int, payload: Membership, db: AsyncSession = Depends(get_db)):
    msg = await db.scalar(select(QueuedMessage).where(QueuedMessage.id == message_id)
                          .options(selectinload(QueuedMessage.categories)))
    if not msg:
        raise HTTPException(404, "消息不存在")
    ids = set(payload.category_ids)
    selected = list(await db.scalars(select(MessageCategory).where(MessageCategory.id.in_(ids))))
    if len(selected) != len(ids):
        raise HTTPException(404, "分类不存在")
    msg.categories = selected
    await db.commit()
    return {"success": True}


@router.post("/{category_id}/share")
async def share(category_id: int, db: AsyncSession = Depends(get_db)):
    category = await db.get(MessageCategory, category_id)
    if not category:
        raise HTTPException(404, "分类不存在")
    if not category.share_token:
        category.share_token = secrets.token_urlsafe(32)
        await db.commit()
    return serialize(category)


@router.delete("/{category_id}/share")
async def unshare(category_id: int, db: AsyncSession = Depends(get_db)):
    category = await db.get(MessageCategory, category_id)
    if not category:
        raise HTTPException(404, "分类不存在")
    category.share_token = None
    await db.commit()
    return {"success": True}


@router.delete("/{category_id}")
async def remove(category_id: int, db: AsyncSession = Depends(get_db)):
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
    for item in msg.resources:
        url = f"{base}/media/{item.id}"
        name = escape(item.file_name)
        kind = _media_kind(item)
        if kind == "image":
            media_tiles.append(
                f'<a class="media-tile is-image" href="{url}" target="_blank" rel="noopener noreferrer" '
                f'data-kind="image" data-src="{url}" data-name="{name}">'
                f'<img loading="lazy" src="{url}" alt="{name}"></a>'
            )
        elif kind == "video":
            media_tiles.append(
                f'<a class="media-tile is-video" href="{url}" target="_blank" rel="noopener noreferrer" '
                f'data-kind="video" data-src="{url}" data-name="{name}">'
                f'<video muted playsinline preload="metadata" disablepictureinpicture src="{url}" aria-label="{name}"></video>'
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
    category = await db.scalar(select(MessageCategory).where(MessageCategory.share_token == token))
    if not category:
        raise HTTPException(404, "外链不存在或已关闭")
    return category


@public.get("/{token}", response_class=HTMLResponse)
async def preview(token: str, before: int | None = Query(None, gt=0), db: AsyncSession = Depends(get_db)):
    category = await shared_category(token, db)
    query = select(QueuedMessage).where(*visible(category.id))
    if before:
        query = query.where(QueuedMessage.id < before)
    rows = list(await db.scalars(query.options(selectinload(QueuedMessage.resources))
                                 .order_by(QueuedMessage.id.desc()).limit(31)))
    base = f"/public/categories/{category.share_token}"
    older = f'<a class="older" href="{base}?before={rows[29].id}">查看更早消息</a>' if len(rows) > 30 else ""
    newer = f'<a class="older" href="{base}">返回最新消息</a>' if before else ""
    name = category.display_name or category.name
    avatar = f'<span class="avatar">{escape(name[0])}</span>'
    if category.avatar_url:
        avatar = f'<img class="avatar" src="{escape(category.avatar_url)}" data-initial="{escape(name[0])}" alt="">'
    posts = "".join(render_post(row, name, avatar, base) for row in reversed(rows[:30]))
    page = template.substitute(name=escape(name), avatar=avatar, base=base,
                               older=older, newer=newer, posts=posts or '<p class="empty">暂无消息</p>')
    return HTMLResponse(page, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@public.get("/{token}/media/{resource_id}")
async def media(token: str, resource_id: int, db: AsyncSession = Depends(get_db)):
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
    return FileResponse(path, media_type=mime, filename=item.file_name,
                        content_disposition_type="inline" if inline else "attachment",
                        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "sandbox"})
