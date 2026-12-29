"""项目里有哪些图片、各标到哪一步。每次都从目录里现看，别的工具改了标注文件也能马上看到。"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, replace
from typing import NamedTuple

from app.core.enums import ImageStatus
from app.core.errors import AppError
from app.repositories.batches import BatchesRepository, BatchRecord
from app.repositories.images import ImagesRepository, frame_index
from app.repositories.labels import LabelsRepository, LabelState
from app.repositories.projects import Project
from app.workers.jobs import JobManager

logger = logging.getLogger("catalog")

_PENDING = LabelState(ImageStatus.PENDING, False)


@dataclass(frozen=True, slots=True)
class Counts:
    total: int
    pending: int
    suggested: int
    done: int
    skipped: int


class ImageEntry(NamedTuple):  # 几万个，比 dataclass 省一半时间
    batch: str
    name: str
    status: ImageStatus
    has_boxes: bool
    class_ids: tuple[int, ...] | None  # 用到了哪些类别，不重复；没让读就是 None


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
        # 几万张要读一会儿，平时不拿着锁，免得别的窗口存不进去。中间有图片换了地方的话，可能在两边都没看到它，
        # 正开着这张图的窗口会以为它没了，没存上的改动就丢了：等挪完，拿着锁再读一遍
        moves = project.moves
        if moves % 2 == 0:
            entries = self._list(project, classes)
            if project.moves == moves:
                return entries
        with project.lock:
            return self._list(project, classes)

    def _list(self, project: Project, classes: bool) -> list[ImageEntry]:
        entries = []
        for record in self._batches.list(project):
            states = self._labels.scan(project, record.key, classes=classes)
            for name in self._images.list(project, record.key):
                state = states.get(name, _PENDING)
                ids = None if not classes else tuple(sorted(set(state.class_ids or ())))
                entries.append(ImageEntry(record.key, name, state.status, state.has_boxes, ids))
        return entries

    def counts(self, project: Project) -> Counts:
        tally: Counter[ImageStatus] = Counter()
        for record in self._batches.list(project):
            states = self._labels.scan(project, record.key)
            tally.update(states.get(name, _PENDING).status for name in self._images.names(project, record.key))
        return Counts(
            total=tally.total(),
            pending=tally[ImageStatus.PENDING],
            suggested=tally[ImageStatus.SUGGESTED],
            done=tally[ImageStatus.DONE],
            skipped=tally[ImageStatus.SKIPPED],
        )

    def class_boxes(self, project: Project) -> tuple[Counter[int], Counter[int]]:
        """每个类别有多少个框：(标好的图片里的, 其余的)。其余包括跳过的和模型标的、没确认的。"""
        done: Counter[int] = Counter()
        others: Counter[int] = Counter()
        for record in self._batches.list(project):
            for state in self._labels.scan(project, record.key, classes=True).values():
                (done if state.status is ImageStatus.DONE else others).update(state.class_ids or ())
        return done, others

    # -- 删 --------------------------------------------------------------------------------

    def delete_batch(self, project: Project, key: str, *, only_if_empty: bool = False) -> None:
        """only_if_empty：里面有图片就留着，不算错。"""
        with self._jobs.hold(project.id, [key]), project.lock:
            record = self._batches.get(project, key)
            if only_if_empty and self._images.names(project, key):
                return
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
        """从视频那一批里删掉的、挪走的帧，再上传同一个视频时不要抽回来。"""
        if record.video is None or not names:
            return
        indexes = {index for name in names if (index := frame_index(name, record.video.sha256)) is not None}
        deleted = tuple(sorted(indexes | set(record.video.deleted_frames)))
        self._batches.save(project, replace(record, video=replace(record.video, deleted_frames=deleted)))

    # -- 挪 --------------------------------------------------------------------------------

    def move_images(self, project: Project, refs: Iterable[tuple[str, str]], to: str) -> int:
        """把这些图片连同标注挪到 to 这一批，返回挪了几张。

        不在了的、本来就在那一批里的不算错，也不算挪了，所以失败后可以原样再来一次。
        """
        wanted: dict[str, list[str]] = defaultdict(list)
        for key, name in dict.fromkeys(refs):
            if key != to:
                wanted[key].append(name)
        moved = 0
        with self._jobs.hold(project.id, {*wanted, to}):
            self._batches.make_folders(project, self._batches.get(project, to))
            for key, names in wanted.items():
                with project.lock:
                    project.moves += 1
                    try:
                        moved += self._move_between(project, key, to, names)
                    finally:
                        project.moves += 1
        logger.info("挪了 %d 张图片到 %s（项目 %s）", moved, to, project.id)
        return moved

    def _move_between(self, project: Project, key: str, to: str, names: list[str]) -> int:
        record = self._batches.find(project, key)
        if record is None:  # 整批都删掉了
            return 0
        here, there = self._images.names(project, key), self._images.names(project, to)
        going = [name for name in names if name in here]
        twice = next((name for name in going if name in there), None)
        if twice is not None:  # 图片名不会重复，除非有人自己往文件夹里放过东西
            raise AppError(
                "IMAGE_NAME_EXISTS", f"「{record.name}」和要挪去的那一批里都有「{twice}」这张图片，请先删掉其中一张再挪"
            )
        # 先记下来再挪：停在中间的话，不会有挪走了却没记的
        self._remember_deleted_frames(project, record, going)
        labelled = self._labels.names(project, to)
        for name in labelled.intersection(going):  # 图片还没到，标注先在了：以前挪到一半停下剩的，可能是旧的
            self._labels.delete(project, to, name)
        for name in going:
            self._move_image(project, key, to, name)
        # 图片已经到了：上次可能停在了最后一步，把它做完。那边没有标注的不动：可能是人后来改回没标的，旧的不能又拿过去；
        # 也可能是有人自己只搬了图片，原来那份就是仅有的一份
        for name in there.intersection(names, labelled):
            self._labels.delete(project, key, name)
        return len(going)

    def _move_image(self, project: Project, key: str, to: str, name: str) -> None:
        """图片在哪一批，那一批里的标注才算数。照着这一条分三步走，停在哪儿，标注都还和图片在一起：

        1. 标注在 to 里也放一份。图片还没动，算数的是原来那份，它没有变。
        2. 图片挪过去。只是换个地方，要么过去了，要么没动；一过去，算数的就是刚放好的那份。
        3. 删掉原来那份标注。

        停在半路，没有图片的那一边会剩下一份多余的标注：列表里看不到，也不会导出，再挪一次就清掉了。
        """
        try:
            self._labels.copy(project, key, name, to)
            self._images.move(project, key, name, to)
        except OSError:
            if self._images.has(project, key, name):  # 图片确实没动，才能把多放的那份收走
                with suppress(OSError):
                    self._labels.delete(project, to, name)
            else:  # 报了错，其实挪过去了：共享文件夹正好断了一下
                self._images.forget_hashes(project)
            raise
        self._labels.delete(project, key, name)
