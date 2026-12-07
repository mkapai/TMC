"""Durable cache for attachments accepted into the message queue."""
import asyncio
import hashlib
import mimetypes
import os
import re
import secrets
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import quote

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from config import Config
from models import MessageResource, QueuedMessage


MEDIA_INGEST_TIMEOUT_SECONDS = 15 * 60


class ResourceCacheError(RuntimeError):
    pass


def image_content_key(file_name, mime_type, sha256):
    mime = (mime_type or "").lower()
    if not mime or mime == "application/octet-stream":
        mime = mimetypes.guess_type(file_name)[0] or ""
    return sha256 if mime.startswith("image/") else None


class ResourceCacheService:
    def __init__(self) -> None:
        self.root = Path(Config.RESOURCE_CACHE_DIR).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def safe_filename(value: Optional[str], fallback: str = "resource.bin") -> str:
        name = Path(value or fallback).name
        name = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", name).strip(" .")
        return name[:240] or fallback

    async def current_size(self, db: AsyncSession) -> int:
        files = select(func.max(MessageResource.file_size).label("size")).group_by(
            func.coalesce(MessageResource.cache_group, MessageResource.public_token)
        ).subquery()
        total = await db.scalar(select(func.sum(files.c.size)))
        return int(total or 0)

    @staticmethod
    def telegram_key(media) -> Optional[str]:
        for kind in ("document", "photo"):
            media_id = getattr(getattr(media, kind, None), "id", None)
            if media_id:
                return f"{kind}:{media_id}"
        return None

    def cached_path(self, resource: MessageResource) -> Optional[Path]:
        path = Path(resource.storage_path).resolve()
        try:
            if self.root in path.parents and path.is_file() and path.stat().st_size == resource.file_size:
                return path
        except OSError:
            pass
        return None

    @staticmethod
    def link_copy(source: Path, destination: Path) -> None:
        # Replace atomically so concurrent preview/download requests keep a valid path.
        temporary = destination.with_name(secrets.token_hex(16) + ".link")
        os.link(source, temporary)
        try:
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    async def reuse_file(self, db, destination, condition, size):
        query = select(MessageResource).where(condition)
        if size:
            query = query.where(MessageResource.file_size == size)
        for resource in await db.scalars(query.order_by(MessageResource.id)):
            source = self.cached_path(resource)
            if source:
                try:
                    self.link_copy(source, destination)
                    return resource
                except OSError:
                    continue
        return None

    async def has_message_image(self, db, message_id, file_name, mime_type, sha256):
        if not image_content_key(file_name, mime_type, sha256):
            return False
        matches = await db.scalars(select(MessageResource).where(
            MessageResource.message_id == message_id, MessageResource.sha256 == sha256,
        ))
        return any(image_content_key(row.file_name, row.mime_type, row.sha256) and self.cached_path(row)
                   for row in matches)

    async def deduplicate(self, db: AsyncSession) -> dict:
        hashes = select(MessageResource.sha256).group_by(MessageResource.sha256).having(
            func.count(MessageResource.id) > 1
        )
        rows = await db.scalars(select(MessageResource).where(MessageResource.sha256.in_(hashes))
                                .order_by(MessageResource.sha256, MessageResource.file_size, MessageResource.id))
        previous = source = None
        merged = saved = skipped = 0
        kept_images = set()
        removed_images = []
        for row in rows:
            path = self.cached_path(row)
            if not path:
                skipped += 1
                continue
            group = (row.sha256, row.file_size)
            if image_content_key(row.file_name, row.mime_type, row.sha256):
                image_key = (row.message_id, group)
                if image_key in kept_images:
                    removed_images.append(row)
                    await db.delete(row)
                    continue
                kept_images.add(image_key)
            if previous != group:
                previous, source = group, path
                cache_group = row.cache_group or row.public_token
                continue
            try:
                if not source.samefile(path):
                    last_link = path.stat().st_nlink == 1
                    self.link_copy(source, path)
                    merged += 1
                    if last_link:
                        saved += row.file_size
                row.cache_group = cache_group
            except OSError:
                skipped += 1
        if removed_images:
            await db.flush()
            # Albums edited in the manager have a stored type; collection albums derive it from the count.
            affected_ids = {row.message_id for row in removed_images}
            remaining = select(MessageResource.message_id).where(MessageResource.message_id.in_(affected_ids)).group_by(
                MessageResource.message_id
            ).having(func.count() == 1)
            await db.execute(update(QueuedMessage).where(
                QueuedMessage.id.in_(remaining), QueuedMessage.message_type == "album"
            ).values(message_type="photo"))
        await db.commit()
        for row in removed_images:
            path = self.cached_path(row)
            if path:
                last_link = path.stat().st_nlink == 1
                self.delete_file(row)
                if last_link and not path.exists():
                    saved += row.file_size
        return {"merged": merged, "removed_images": len(removed_images), "saved_bytes": saved, "skipped": skipped}

    async def ensure_capacity(self, db: AsyncSession, incoming_size: int) -> None:
        limit = int(Config.RESOURCE_CACHE_MAX_GB * 1024 ** 3)
        if limit > 0 and await self.current_size(db) + max(incoming_size, 0) > limit:
            raise ResourceCacheError(
                f"资源缓存已达到 {Config.RESOURCE_CACHE_MAX_GB:g} GB 上限，请删除旧消息后重试"
            )

    async def cache_telegram_media(
        self,
        db: AsyncSession,
        queued_message: QueuedMessage,
        telegram_message,
        telegram_client,
        *,
        deadline: Optional[float] = None,
    ) -> Optional[MessageResource]:
        media = getattr(telegram_message, "media", None)
        if media is None or media.__class__.__name__ == "MessageMediaWebPage":
            return None

        file_info = getattr(telegram_message, "file", None)
        expected_size = int(getattr(file_info, "size", 0) or 0)
        media_key = self.telegram_key(media)

        original_name = getattr(file_info, "name", None)
        extension = getattr(file_info, "ext", None) or ""
        telegram_message_id = getattr(telegram_message, "id", queued_message.source_message_id)
        fallback = f"telegram-{telegram_message_id}{extension}"
        file_name = self.safe_filename(original_name, fallback)
        mime_type = getattr(file_info, "mime_type", None) or mimetypes.guess_type(file_name)[0]

        token = secrets.token_hex(32)
        message_dir = (self.root / str(queued_message.id)).resolve()
        if self.root not in message_dir.parents:
            raise ResourceCacheError("无效的资源缓存路径")
        message_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(file_name).suffix[:16]
        storage_path = message_dir / f"{token}{suffix}"

        if deadline is None:
            deadline = asyncio.get_running_loop().time() + MEDIA_INGEST_TIMEOUT_SECONDS
        actual_path = storage_path
        try:
            cached = await self.reuse_file(db, storage_path, MessageResource.telegram_media_key == media_key,
                                           expected_size) if media_key else None
            if cached:
                size, sha256 = cached.file_size, cached.sha256
            else:
                if expected_size and not await db.scalar(select(MessageResource.id).where(
                    MessageResource.file_size == expected_size
                ).limit(1)):
                    await self.ensure_capacity(db, expected_size)
                try:
                    async with asyncio.timeout_at(deadline):
                        downloaded = await telegram_client.download_media(telegram_message, file=str(storage_path))
                except TimeoutError as exc:
                    raise ResourceCacheError("Telegram 附件摄取超时，请重试") from exc
                actual_path = Path(downloaded or storage_path).resolve()
                if not downloaded or not actual_path.is_file() or message_dir not in actual_path.parents:
                    raise ResourceCacheError("Telegram 附件下载失败")

                size = actual_path.stat().st_size
                if not size or (expected_size and size != expected_size):
                    raise ResourceCacheError("Telegram 附件下载不完整，请重试")
                with actual_path.open("rb") as stream:
                    sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
            if await self.has_message_image(db, queued_message.id, file_name, mime_type, sha256):
                actual_path.unlink()
                return None
            if not cached:
                cached = await self.reuse_file(db, actual_path, MessageResource.sha256 == sha256, size)
                if not cached:
                    await self.ensure_capacity(db, size)
        except (Exception, asyncio.CancelledError):
            if message_dir in actual_path.parents:
                actual_path.unlink(missing_ok=True)
            try:
                message_dir.rmdir()
            except OSError:
                pass
            raise

        resource = MessageResource(
            message_id=queued_message.id,
            public_token=token,
            storage_path=str(actual_path),
            file_name=file_name,
            mime_type=mime_type,
            file_size=size,
            sha256=sha256,
            telegram_media_key=media_key,
            cache_group=(cached.cache_group or cached.public_token) if cached else None,
        )
        db.add(resource)
        await db.flush()
        return resource

    async def cache_telegram_media_group(
        self,
        db: AsyncSession,
        queued_message: QueuedMessage,
        telegram_messages: Iterable,
        telegram_client,
    ) -> list[MessageResource]:
        deadline = asyncio.get_running_loop().time() + MEDIA_INGEST_TIMEOUT_SECONDS
        resources = []
        try:
            for telegram_message in telegram_messages:
                resource = await self.cache_telegram_media(
                    db, queued_message, telegram_message, telegram_client, deadline=deadline
                )
                if resource:
                    resources.append(resource)
            return resources
        except (Exception, asyncio.CancelledError):
            for resource in resources:
                self.delete_file(resource)
                await db.delete(resource)
            raise

    async def cache_uploaded_file(
        self,
        db: AsyncSession,
        queued_message: QueuedMessage,
        upload,
    ) -> Optional[MessageResource]:
        file_name = self.safe_filename(getattr(upload, "filename", None))
        mime_type = getattr(upload, "content_type", None) or mimetypes.guess_type(file_name)[0]
        token = secrets.token_hex(32)
        message_dir = (self.root / str(queued_message.id)).resolve()
        if self.root not in message_dir.parents:
            raise ResourceCacheError("无效的资源缓存路径")
        message_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(file_name).suffix[:16]
        storage_path = message_dir / f"{token}{suffix}"
        digest = hashlib.sha256()
        size = 0

        try:
            with storage_path.open("wb") as stream:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    digest.update(chunk)
                    stream.write(chunk)
            if size == 0:
                raise ResourceCacheError("不能上传空文件")
            if await self.has_message_image(db, queued_message.id, file_name, mime_type, digest.hexdigest()):
                storage_path.unlink()
                return None
            cached = await self.reuse_file(db, storage_path, MessageResource.sha256 == digest.hexdigest(), size)
            if not cached:
                await self.ensure_capacity(db, size)
        except Exception:
            storage_path.unlink(missing_ok=True)
            try:
                message_dir.rmdir()
            except OSError:
                pass
            raise

        resource = MessageResource(
            message_id=queued_message.id,
            public_token=token,
            storage_path=str(storage_path),
            file_name=file_name,
            mime_type=mime_type,
            file_size=size,
            sha256=digest.hexdigest(),
            cache_group=(cached.cache_group or cached.public_token) if cached else None,
        )
        db.add(resource)
        await db.flush()
        return resource

    def public_url(self, resource: MessageResource) -> str:
        path = f"/public/resources/{resource.public_token}/{quote(resource.file_name)}"
        return f"{Config.PUBLIC_BASE_URL}{path}" if Config.PUBLIC_BASE_URL else path

    def delete_file(self, resource: MessageResource) -> None:
        path = Path(resource.storage_path).resolve()
        if self.root == path or self.root not in path.parents:
            return
        try:
            path.unlink(missing_ok=True)
            path.parent.rmdir()
        except OSError:
            pass


_resource_cache = None


def get_resource_cache() -> ResourceCacheService:
    global _resource_cache
    if _resource_cache is None:
        _resource_cache = ResourceCacheService()
    return _resource_cache
