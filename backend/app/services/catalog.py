"""项目里有哪些图片、各标到哪一步。每次都从目录里现看，别的工具改了标注文件也能马上看到。"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace

from app.core.enums import ImageStatus
from app.repositories.batches import BatchesRepository, BatchRecord
from app.repositories.images import ImagesRepository
from app.repositories.labels import LabelsRepository, LabelState
from app.repositories.projects import Project
from app.workers.jobs import JobManager

logger = logging.getLogger("catalog")

_PENDING = LabelState(ImageStatus.PENDING, False)


@dataclass(slots=True)
class Counts:
    total: int = 0
    pending: int = 0
    suggested: int = 0
    done: int = 0
    skipped: int = 0


@dataclass(frozen=True, slots=True)
class ImageEntry:
    batch: str
    name: str
    status: ImageStatus
    has_boxes: bool
    class_ids: tuple[int, ...] | None  # 用到了哪些类别，不重复；没让读就是 None


@dataclass(frozen=True, slots=True)
class BatchView:
    record: BatchRecord
    counts: Counts
    cover: str | None  # 封面用哪张图


def _count(states: Iterable[LabelState]) -> Counts:
    tally = Counter(state.status for state in states)
    return Counts(
        total=tally.total(),
        pending=tally[ImageStatus.PENDING],
        suggested=tally[ImageStatus.SUGGESTED],
        done=tally[ImageStatus.DONE],
        skipped=tally[ImageStatus.SKIPPED],
    )


class Catalog:
    def __init__(
        self, batches: BatchesRepository, images: ImagesRepository, labels: LabelsRepository, jobs: JobManager
    ) -> None:
        self._batches = batches
        self._images = images
        self._labels = labels
        self._jobs = jobs

    # -- 看 --------------------------------------------------------------------------------

    def images(self, project: Project, *, classes: bool = False) -> list[ImageEntry]:
        """全部图片，先进来的批次在前。"""
        entries = []
        for record in self._batches.list(project):
            for name, state in self._states(project, record.key, classes=classes):
                ids = None if not classes else tuple(sorted(set(state.class_ids or ())))
                entries.append(ImageEntry(record.key, name, state.status, state.has_boxes, ids))
        return entries

    def batches(self, project: Project) -> list[BatchView]:
        views = []
        for record in self._batches.list(project):
            states = self._states(project, record.key)
            views.append(BatchView(record, _count(state for _, state in states), states[0][0] if states else None))
        return views

    def counts(self, project: Project) -> Counts:
        return _count(
            state for record in self._batches.list(project) for _, state in self._states(project, record.key)
        )

    def class_boxes(self, project: Project) -> tuple[Counter[int], Counter[int]]:
        """每个类别有多少个框：(标好的图片里的, 其余的)。其余包括跳过的和模型标的、没确认的。"""
        done: Counter[int] = Counter()
        others: Counter[int] = Counter()
        for record in self._batches.list(project):
            for state in self._labels.scan(project, record.key, classes=True).values():
                (done if state.status is ImageStatus.DONE else others).update(state.class_ids or ())
        return done, others

    def _states(self, project: Project, key: str, *, classes: bool = False) -> list[tuple[str, LabelState]]:
        states = self._labels.scan(project, key, classes=classes)
        return [(name, states.get(name, _PENDING)) for name in self._images.list(project, key)]

    # -- 删 --------------------------------------------------------------------------------

    def delete_batch(self, project: Project, key: str) -> None:
        with self._jobs.hold(project.id, [key]), project.lock:
            record = self._batches.get(project, key)
            self._batches.delete(project, record)
            self._images.forget_hashes(project)
        logger.info("删除了一批图片：%s（项目 %s）", key, project.id)

    def delete_images(self, project: Project, refs: Iterable[tuple[str, str]]) -> int:
        """删掉这些图片和它们的标注，返回真正删掉几张；本来就不在的不算错，所以失败后可以原样再来一次。"""
        wanted: dict[str, list[str]] = defaultdict(list)
        for key, name in refs:
            wanted[key].append(name)
        deleted = 0
        with self._jobs.hold(project.id, wanted):
            for key, names in wanted.items():
                with project.lock:
                    record = self._batches.get(project, key)
                    gone = []
                    for name in names:
                        # 图片先删：停在中间时剩下没有图片的标注，列表里看不到，也不会导出
                        if self._images.delete(project, key, name):
                            gone.append(name)
                        self._labels.delete(project, key, name)
                    self._remember_deleted_frames(project, record, gone)
                    self._images.forget_hashes(project)
                    deleted += len(gone)
        logger.info("删除了 %d 张图片（项目 %s）", deleted, project.id)
        return deleted

    def _remember_deleted_frames(self, project: Project, record: BatchRecord, names: list[str]) -> None:
        if record.video is None or not names:
            return
        prefix = f"{record.key}_"
        indexes = {int(name.removeprefix(prefix)) for name in names if name.removeprefix(prefix).isdigit()}
        deleted = tuple(sorted(indexes | set(record.video.deleted_frames)))
        self._batches.save(project, replace(record, video=replace(record.video, deleted_frames=deleted)))
