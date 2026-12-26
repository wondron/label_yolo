"""收上传的文件。请求体就是文件本身，不是表单：边收边写盘，几个 GB 的视频也不占内存。"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import AppError
from app.repositories.projects import Project

_WRITE_SIZE = 4 * 2**20
_FREE_SPACE_MARGIN = 2**30  # 给抽出来的图片留的


@dataclass(frozen=True, slots=True)
class Upload:
    path: Path
    sha256: str

    def discard(self) -> None:
        self.path.unlink(missing_ok=True)


def _size_text(size: int) -> str:
    return f"{size / 2**30:g} GB" if size >= 2**30 else f"{size / 2**20:g} MB"


def _check_size(size: int, limit: int) -> None:
    if size > limit:
        raise AppError("FILE_TOO_LARGE", f"文件超过 {_size_text(limit)} 的上限，可以在 config.yaml 里调大")


async def receive_bytes(body: AsyncIterator[bytes], *, limit: int) -> bytes:
    """收进内存，给图片用。"""
    data = bytearray()
    async for chunk in body:
        data += chunk
        _check_size(len(data), limit)
    if not data:
        raise AppError("EMPTY_FILE", "文件是空的")
    return bytes(data)


async def receive_file(
    project: Project, body: AsyncIterator[bytes], *, suffix: str, limit: int, declared_size: int | None
) -> Upload:
    """收进 .cache/uploads，给视频和模型用。中途断了不留半个文件。"""
    if declared_size is not None:
        _check_size(declared_size, limit)
        free = shutil.disk_usage(project.root).free
        if free < declared_size + _FREE_SPACE_MARGIN:
            raise AppError("INSUFFICIENT_STORAGE", f"项目所在的磁盘只剩 {free / 2**30:.1f} GB，放不下")
    path = project.uploads_dir / f"{uuid.uuid4().hex}.{suffix}"
    digest = hashlib.sha256()
    size = 0
    buffer = bytearray()
    try:
        with path.open("wb") as file:

            def flush(data: bytes) -> None:
                file.write(data)
                digest.update(data)

            async for chunk in body:
                size += len(chunk)
                _check_size(size, limit)
                buffer += chunk
                if len(buffer) >= _WRITE_SIZE:
                    data = bytes(buffer)
                    buffer.clear()
                    await asyncio.to_thread(flush, data)  # 写盘时别的请求照样有人理
            await asyncio.to_thread(flush, bytes(buffer))
        if size == 0:
            raise AppError("EMPTY_FILE", "文件是空的")
    except BaseException:  # 包括用户关掉了页面
        path.unlink(missing_ok=True)
        raise
    return Upload(path, digest.hexdigest())
