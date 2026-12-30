"""图片文件。

图片名在整个项目里不重复，导出时可以放进同一个文件夹；挪到别的批次去，名字也不变：
    上传、导入的    <原文件名>_<内容指纹前 12 位>
    视频抽的帧      <视频那一批的 key>_<第几帧，6 位>，那一批的 key 是 <视频名>_<视频指纹前 8 位>
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

import numpy as np

from app.clients.image_codec import decode_image, make_thumbnail, read_size
from app.core.constants import IMAGE_SUFFIXES, KEY_PATTERN
from app.core.errors import AppError
from app.repositories.files import atomic_write, move_file, open_file, read_file, remove_file
from app.repositories.naming import natural_key, slugify
from app.repositories.projects import Project

_STORED_SUFFIXES = tuple(dict.fromkeys(IMAGE_SUFFIXES.values()))
_NAME = re.compile(KEY_PATTERN)
_HASH_LENGTH = 12  # 48 位：十万张不同的图片里碰巧有两张一样的可能不到十万分之二
_WITH_HASH = re.compile(rf".*_([0-9a-f]{{{_HASH_LENGTH}}})")
_VIDEO_HASH_LENGTH = 8
# 帧号不到 12 位，所以不会把上传的图片最后那段指纹看成帧号
_FRAME = re.compile(rf".+_([0-9a-f]{{{_VIDEO_HASH_LENGTH}}})_([0-9]{{6,{_HASH_LENGTH - 1}}})")


def image_name(file_stem: str, sha256: str) -> str:
    return f"{slugify(file_stem, limit=60, fallback='image')}_{sha256[:_HASH_LENGTH]}"


def video_key(file_stem: str, sha256: str) -> str:
    return f"{slugify(file_stem, fallback='video')}_{sha256[:_VIDEO_HASH_LENGTH]}"


def frame_name(key: str, index: int) -> str:
    return f"{key}_{index:06d}"


def frame_index(name: str, sha256: str) -> int | None:
    """是这段视频的第几帧，不是它的帧就是 None。

    看名字里的视频指纹，不看在哪一批：帧会挪到别的批次去；视频那一批删掉以后，换个文件名再传，key 也会变。
    """
    match = _FRAME.fullmatch(name)
    return int(match.group(2)) if match and match.group(1) == sha256[:_VIDEO_HASH_LENGTH] else None


class ImagesRepository:
    def names(self, project: Project, key: str) -> set[str]:
        """这一批有哪些图片，不分先后。名字不合规矩的不是从页面进来的，页面也打不开，不算。"""
        try:
            files = os.listdir(project.images_dir / key)
        except FileNotFoundError:
            return set()
        parts = (file.rpartition(".") for file in files)
        return {stem for stem, dot, suffix in parts if dot + suffix in _STORED_SUFFIXES and _NAME.fullmatch(stem)}

    def list(self, project: Project, key: str) -> list[str]:
        """按人习惯的顺序；视频的帧就是时间顺序。"""
        return sorted(self.names(project, key), key=natural_key)

    def frames(self, project: Project, sha256: str) -> dict[int, str]:
        """这段视频已经抽出来的帧：第几帧 -> 现在在哪一批。要拿着 project.lock，免得漏掉正在挪的。"""
        return {
            index: path.parent.name
            for path in project.images_dir.glob("*/*")
            if path.suffix in _STORED_SUFFIXES and (index := frame_index(path.stem, sha256)) is not None
        }

    def path(self, project: Project, key: str, name: str) -> Path:
        found = self._find(project, key, name)
        if found is None:
            raise AppError("IMAGE_NOT_FOUND", "没有这张图片，可能已被删除，或者挪到别的批次去了")
        return found

    def has(self, project: Project, key: str, name: str) -> bool:
        return self._find(project, key, name) is not None

    def where(self, project: Project, name: str) -> str | None:
        """这张图现在在哪一批，不在了是 None。图片名全项目不重复，挪了也不变。"""
        keys = (path.name for path in project.images_dir.iterdir())
        return next((key for key in keys if self.has(project, key, name)), None)

    def read(self, project: Project, key: str, name: str) -> np.ndarray | None:
        """像素（BGR）；文件不在了或者坏了返回 None。"""
        found = self._find(project, key, name)
        try:
            return None if found is None else decode_image(read_file(found))
        except FileNotFoundError:
            return None

    def sizes(self, project: Project, key: str, names: set[str]) -> dict[str, tuple[int, int]]:
        """这批里这几张图的 (宽, 高)，读不出来的不在里面。只读文件头，没变过的不会重读。"""
        wanted = {}
        try:
            with os.scandir(project.images_dir / key) as entries:
                for entry in entries:
                    stem, dot, suffix = entry.name.rpartition(".")
                    if dot + suffix in _STORED_SUFFIXES and stem in names:
                        wanted[stem] = entry
        except FileNotFoundError:
            pass
        # 几张一起读：Windows 的杀毒在新文件第一次打开时要扫一遍，一张张来的话，几千张要等一分钟
        with ThreadPoolExecutor(8) as pool:
            sizes = zip(wanted, pool.map(lambda entry: self._cached_size(project, entry), wanted.values()))
            return {stem: size for stem, size in sizes if size is not None}

    @staticmethod
    def _cached_size(project: Project, entry: os.DirEntry[str]) -> tuple[int, int] | None:
        path = Path(entry.path)
        try:
            stat = entry.stat()
            cached = project.size_cache.get(entry.path)
            if cached is not None and cached[:2] == (stat.st_mtime_ns, stat.st_size):
                return cached[2]
            with open_file(path) as file:
                size = read_size(file)
            if size is None:  # 文件头看不懂，不一定解不出来
                image = decode_image(read_file(path))
                size = None if image is None else (image.shape[1], image.shape[0])
        except FileNotFoundError:  # 列目录之后被删掉了
            return None
        project.size_cache[entry.path] = (stat.st_mtime_ns, stat.st_size, size)
        return size

    def add(self, project: Project, key: str, name: str, suffix: str, data: bytes) -> None:
        directory = project.images_dir / key
        directory.mkdir(exist_ok=True)
        atomic_write(directory / f"{name}{suffix}", data)

    def delete(self, project: Project, key: str, name: str) -> bool:
        """图片和它的缩略图，不包括标注。"""
        remove_file(self._thumbnail_path(project, key, name))
        found = self._find(project, key, name)
        return found is not None and remove_file(found)

    def move(self, project: Project, key: str, name: str, to: str) -> None:
        """挪到 to 这一批，名字不变，不包括标注。要拿着 project.lock，那边要有文件夹、没有同名的图片。"""
        source = self.path(project, key, name)
        target = project.images_dir / to / source.name
        move_file(source, target)
        if project.image_hashes is not None and (match := _WITH_HASH.fullmatch(name)):
            project.image_hashes[match.group(1)] = f"{to}/{name}"
        if (size := project.size_cache.pop(str(source), None)) is not None:  # 免得挪完又把宽高全读一遍
            project.size_cache[str(target)] = size
        with suppress(OSError):  # 没有缩略图，或者正被占着：用到时会现做
            os.replace(self._thumbnail_path(project, key, name), self._thumbnail_path(project, to, name))

    def thumbnail(self, project: Project, key: str, name: str) -> Path:
        """第一次用到时生成。"""
        path = self._thumbnail_path(project, key, name)
        if not path.is_file():
            data = make_thumbnail(read_file(self.path(project, key, name)))
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(path, data)
        return path

    # -- 认出重复的图片 -------------------------------------------------------------------------

    def hashes(self, project: Project) -> dict[str, str]:
        """内容指纹 -> 「批次/图片」。指纹就在文件名里，列一遍目录就有了。要拿着 project.lock。"""
        if project.image_hashes is None:
            project.image_hashes = {
                match.group(1): f"{path.parent.name}/{path.stem}"
                for path in project.images_dir.glob("*/*")
                if path.suffix in _STORED_SUFFIXES and (match := _WITH_HASH.fullmatch(path.stem))
            }
        return project.image_hashes

    @staticmethod
    def hash_of(sha256: str) -> str:
        return sha256[:_HASH_LENGTH]

    @staticmethod
    def forget_hashes(project: Project) -> None:
        """删过图片，或者说不准图片在哪儿了：下次用到时重新列。"""
        project.image_hashes = None

    # -- 路径 ----------------------------------------------------------------------------------

    @staticmethod
    def _find(project: Project, key: str, name: str) -> Path | None:
        paths = (project.images_dir / key / f"{name}{suffix}" for suffix in _STORED_SUFFIXES)
        return next((path for path in paths if path.is_file()), None)

    @staticmethod
    def _thumbnail_path(project: Project, key: str, name: str) -> Path:
        return project.thumbs_dir / key / f"{name}.jpg"
