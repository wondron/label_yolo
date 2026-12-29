"""批次：一起进来的一批图片，比如一段视频抽的帧、一次上传的照片。

划分训练集和验证集要用到它：同一段视频里相邻的帧几乎一样，不能一张在训练集、下一张在验证集。
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from app.core.enums import BatchKind
from app.core.errors import AppError
from app.repositories.files import atomic_write, read_file, remove_file
from app.repositories.projects import Project

logger = logging.getLogger("batches")


@dataclass(frozen=True, slots=True)
class VideoSource:
    sha256: str
    width: int
    height: int
    fps: float  # 文件里没写就是 0
    duration_seconds: float  # 同上
    interval_seconds: float  # 最近一次上传时选的
    complete: bool = False  # 该抽的帧都抽完了
    warning: str | None = None  # 抽完了，但有件事应该让人知道
    # 在页面上删掉的、挪到别的批次去的帧：再上传同一个视频也不会把它们抽回来
    deleted_frames: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class BatchRecord:
    """batches/<key>.json"""

    key: str
    name: str
    kind: BatchKind
    created_at: str
    video: VideoSource | None = None  # 只有视频抽的帧才有


class BatchesRepository:
    def list(self, project: Project) -> list[BatchRecord]:
        """先进来的在前。读不懂的记录跳过并写进日志，别的照常能用。"""
        records = []
        for path in project.batches_dir.glob("*.json"):
            try:
                records.append(self._load(path))
            except (ValueError, TypeError, KeyError) as exc:
                logger.warning("跳过读不懂的批次记录 %s：%s", path, exc)
        return sorted(records, key=lambda record: (record.created_at, record.key))

    def get(self, project: Project, key: str) -> BatchRecord:
        record = self.find(project, key)
        if record is None:
            raise AppError("BATCH_NOT_FOUND", "没有这批图片，可能已被删除")
        return record

    def find(self, project: Project, key: str) -> BatchRecord | None:
        try:
            return self._load(project.batches_dir / f"{key}.json")
        except FileNotFoundError:
            return None

    def find_video(self, project: Project, sha256: str) -> BatchRecord | None:
        return next((record for record in self.list(project) if record.video and record.video.sha256 == sha256), None)

    def save(self, project: Project, record: BatchRecord) -> None:
        text = json.dumps(asdict(record), ensure_ascii=False, indent=2) + "\n"
        atomic_write(project.batches_dir / f"{record.key}.json", text.encode("utf-8"), durable=True)

    def make_folders(self, project: Project, record: BatchRecord) -> None:
        """平时用到哪个才建哪个；往里挪图片之前先都建好。"""
        for parent in (project.images_dir, project.labels_dir, project.thumbs_dir):
            (parent / record.key).mkdir(parents=True, exist_ok=True)

    def delete(self, project: Project, record: BatchRecord) -> None:
        """连同图片、标注和缩略图。记录最后删：中途失败的话它还在列表里，可以再删一次。"""
        for parent in (project.thumbs_dir, project.labels_dir, project.images_dir):
            if (parent / record.key).exists():
                shutil.rmtree(parent / record.key)
        remove_file(project.batches_dir / f"{record.key}.json")

    @staticmethod
    def _load(path: Path) -> BatchRecord:
        data = json.loads(read_file(path).decode("utf-8"))
        video = data.get("video")
        if video is not None:
            video = VideoSource(**{**video, "deleted_frames": tuple(video.get("deleted_frames") or ())})
        if data["key"] != path.stem:
            raise ValueError("key 和文件名对不上")
        return BatchRecord(data["key"], data["name"], BatchKind(data["kind"]), data["created_at"], video)
