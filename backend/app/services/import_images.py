"""把一张图片放进项目。"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import PurePath

from app.clients.image_codec import upright
from app.core.constants import IMAGE_SUFFIXES
from app.core.enums import BatchKind
from app.core.errors import AppError
from app.core.settings import ImportSettings
from app.repositories.batches import BatchesRepository, BatchRecord
from app.repositories.images import ImagesRepository, image_name
from app.repositories.naming import slugify
from app.repositories.projects import Project, utc_now


@dataclass(frozen=True, slots=True)
class StoredImage:
    batch: str
    name: str
    # 项目里已经有内容一样的图片，没有再存一份；batch 和 name 说的是原来那张
    duplicate: bool


def new_batch(name: str, kind: BatchKind) -> BatchRecord:
    """key 会当文件夹名用，后面的随机串让两批同名的分得开。"""
    return BatchRecord(f"{slugify(name, fallback='batch')}_{uuid.uuid4().hex[:6]}", name, kind, utc_now())


class ImportImages:
    def __init__(self, batches: BatchesRepository, images: ImagesRepository, settings: ImportSettings) -> None:
        self._batches = batches
        self._images = images
        self._settings = settings

    def create_batch(self, project: Project, name: str) -> BatchRecord:
        record = new_batch(name, BatchKind.IMAGES)
        self._batches.save(project, record)
        return record

    def store(self, project: Project, key: str, file_name: str, data: bytes) -> StoredImage:
        suffix = IMAGE_SUFFIXES.get(PurePath(file_name).suffix.lower())
        if suffix is None:
            kinds = "、".join(item.lstrip(".") for item in IMAGE_SUFFIXES)
            raise AppError("UNSUPPORTED_FILE", f"不支持这种文件，可以用的图片格式：{kinds}")
        sha256 = hashlib.sha256(data).hexdigest()
        fingerprint = self._images.hash_of(sha256)
        with project.lock:
            known = self._images.hashes(project).get(fingerprint)
        if known is None:
            data, suffix = upright(data, suffix, self._settings.jpeg_quality)  # 费时间，不占着锁做
        with project.lock:
            hashes = self._images.hashes(project)
            known = hashes.get(fingerprint)  # 期间别的请求可能传了同一张
            if known is not None:
                batch, name = known.split("/")
                return StoredImage(batch, name, duplicate=True)
            self._batches.get(project, key)  # 期间这一批可能被删了
            name = image_name(PurePath(file_name).stem, sha256)
            self._images.add(project, key, name, suffix, data)
            hashes[fingerprint] = f"{key}/{name}"
        return StoredImage(key, name, duplicate=False)
