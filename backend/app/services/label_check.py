"""标注质检：用模型把标好的图片再跑一遍，找出和标注对不上的，人逐处决定按模型改还是不改。

比的是「现在让模型标这张图，会标成什么」，和自动标注走同一条路：检测模型、类别对应，再加上开着的分类器。检查本身不动标注文件，
人说按模型改，才改那一张。模型找到的框都留在结果里：标注在别处改过以后，拿它重新比，不用再跑模型。
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from weakref import WeakKeyDictionary

from app.clients.detector import OnnxDetector
from app.core.enums import FixAction, FixState, ImageStatus, JobKind, JobStatus, LabelDifference
from app.core.errors import AppError
from app.core.settings import ModelSettings
from app.repositories.batches import BatchesRepository
from app.repositories.choices import ChoicesRepository
from app.repositories.classes import ClassesRepository
from app.repositories.images import ImagesRepository
from app.repositories.label_checks import (
    CheckedImage,
    CheckRecord,
    Difference,
    Entry,
    LabelChecksRepository,
    UnjudgedPair,
)
from app.repositories.labels import Annotation, Box, LabelsRepository, LabelStamp, format_label, parse_label
from app.repositories.models import ModelFile, ModelsRepository
from app.repositories.projects import Project, utc_now
from app.services.auto_label import match_classes
from app.services.box_classifiers import BoxClassifiers, BoxSorter
from app.services.label_compare import (
    apply_difference,
    class_rule,
    compare,
    involves,
    revert_difference,
    same_difference,
    weight,
)
from app.workers.jobs import Job, JobManager

logger = logging.getLogger("label_check")

_STATE_AFTER = {FixAction.APPLY: FixState.APPLIED, FixAction.KEEP: FixState.KEPT, FixAction.UNDO: FixState.OPEN}


@dataclass(frozen=True, slots=True)
class CheckNumbers:
    """一次检查里数出来的。除了 open，都是检查时的，以后处理了也不变。"""

    open: int  # 还有几张图有没处理的
    kinds: Counter[LabelDifference]  # 每种差异各几处
    # 按类别分开，比过标注框的类别都在里面。漏标的算在模型说的那一类上，别的算在标注的那一类上
    classes: dict[int, Counter[LabelDifference]]


def count(record: CheckRecord) -> CheckNumbers:
    """检查时的差异以后不变，所以接着上次数到的往下数：两万张图有几十万处，每点一下都从头数的话，人要等。"""
    whole, tally = record.images, record.tally
    images = list(whole)  # 检查的线程可能正在往里加
    done, before = tally[1:] if tally is not None and tally[0] is whole else (0, {})  # 删过类别：换了一份，从头数
    classes = {class_id: Counter(kinds) for class_id, kinds in before.items()}
    for image in images[done:]:
        for difference in image.original:
            box = difference.label or difference.found
            classes.setdefault(box.class_id, Counter())[difference.kind] += 1
    record.tally = whole, len(images), classes  # 整个换掉，不改旧的：几个请求同时来数，谁后写都是对的
    classes = {class_id: Counter() for class_id in list(record.labels)} | classes
    return CheckNumbers(sum(image.open for image in images), sum(classes.values(), Counter()), classes)


class LabelCheck:
    def __init__(
        self, batches: BatchesRepository, images: ImagesRepository, labels: LabelsRepository, classes: ClassesRepository,
        models: ModelsRepository, choices: ChoicesRepository, box_classifiers: BoxClassifiers,
        checks: LabelChecksRepository, jobs: JobManager, settings: ModelSettings,
    ) -> None:
        self._batches = batches
        self._images = images
        self._labels = labels
        self._classes = classes
        self._models = models
        self._choices = choices
        self._box_classifiers = box_classifiers
        self._checks = checks
        self._jobs = jobs
        self._settings = settings
        # 每个项目最近一次检查，None 是没有。跟着打开的项目走：移出列表再打开，重新从文件读
        self._records: WeakKeyDictionary[Project, CheckRecord | None] = WeakKeyDictionary()

    def latest(self, project: Project) -> CheckRecord | None:
        """最近一次检查，正在做的也算。第一次问到这个项目才去读文件。"""
        with project.lock:
            if project not in self._records:
                self._records[project] = self._checks.load(project)
            return self._records[project]

    # -- 检查 --------------------------------------------------------------------------------

    def start(self, project: Project, *, model: str, confidence: float, iou: float, keys: Iterable[str]) -> Job:
        """该报的错在这里就报。类别对应用「自动标注」页记着的那一份，没选过的按同名。"""
        file = self._models.get(project, model)
        saved = self._choices.load(project)
        chosen = {} if saved is None else saved.class_map
        wanted = {self._batches.get(project, key).key for key in keys}
        batches = [record.key for record in self._batches.list(project) if record.key in wanted]
        images = [(key, name) for key in batches for name in self._labelled(project, key)]
        if not images:
            raise AppError("NOTHING_TO_CHECK", "选的图片里没有标好的。先标一些，再来检查")
        record = CheckRecord(file.name, confidence, iou, tuple(batches), len(images))
        job = Job(
            kind=JobKind.LABEL_CHECK, project_id=project.id, title="标注质检", subject=file.name,
            work=lambda job: self._run(project, record, file, chosen, images, job),
            batches=frozenset(batches), total=len(images),
        )
        job.clean_up = lambda: self._close(project, record, job)
        with project.lock:
            if any(other.active and other.kind is JobKind.LABEL_CHECK for other in self._jobs.list(project.id)):
                raise AppError("CHECK_BUSY", "标注质检正在进行，请等它做完，或者先停止")
            return self._jobs.submit(job)

    def _labelled(self, project: Project, key: str) -> list[str]:
        """标好了的，没有框的负样本也算。没标的、待确认的、跳过的不比。"""
        states = self._labels.scan(project, key)
        return [
            name for name in self._images.list(project, key)
            if name in states and states[name].status is ImageStatus.DONE
        ]

    def _run(
        self, project: Project, record: CheckRecord, file: ModelFile, chosen: Mapping[str, int | None],
        images: Sequence[tuple[str, str]], job: Job,
    ) -> str:
        record.started_at = utc_now()  # 前面可能排了很久的队
        job.note = "正在加载模型"
        # 局部变量：从这里返回时，模型和它占的显存一起还掉
        detector = OnnxDetector(file.path, use_gpu=self._settings.use_gpu, device_id=self._settings.device_id)
        names = self._classes.list(project)
        classes = match_classes(detector.names, chosen, names)
        if not classes:
            raise AppError(
                "CLASSES_NOT_MAPPED",
                "模型的类别和项目的类别一个也没对上，没有能比的。请到「自动标注」页选好类别对应，或者换一个模型",
            )
        sorter = self._box_classifiers.sorter(project, set(classes.values()))
        record.device = detector.device
        record.known = frozenset(sorter.class_ids.union(classes.values()))
        record.pairs = tuple(UnjudgedPair(*item.class_ids, item.min_side) for item in sorter.classifiers)
        record.skipped = {class_id: 0 for class_id in range(len(names)) if class_id not in record.known}
        # 先记下标注文件现在的样子再去读：读的时候正好有人改了，以后也看得出来
        stamps = {key: self._labels.stamps(project, key) for key in record.batches}
        job.note = f"用 {detector.device} 运行"
        for key, name in images:
            job.check()
            self._check_image(project, record, detector, classes, sorter, key, name, stamps[key].get(name))
            with project.lock:
                record.done += 1
                self._records[project] = record  # 比完第一张才顶替上一次的：加载不了模型的话，上一次的还在
            job.done += 1
        return _summary(record)

    def _check_image(
        self, project: Project, record: CheckRecord, detector: OnnxDetector, classes: Mapping[int, int],
        sorter: BoxSorter, key: str, name: str, stamp: LabelStamp | None,
    ) -> None:
        """模型在算的时候不占着锁，人照常能保存。"""
        try:
            with project.lock:
                annotation = self._labels.read(project, key, name)
        except AppError as exc:  # 标注文件被改坏了：这一张不比，别的照常
            logger.warning("%s/%s：%s", key, name, exc.detail)
            record.unreadable += 1
            return
        if annotation.status is not ImageStatus.DONE:  # 开始以后，有人把它改成了跳过或者没标
            return
        image = self._images.read(project, key, name)
        if image is None:
            logger.warning("%s/%s 不在了或者坏了，跳过", key, name)
            record.unreadable += 1
            return
        detections, _ = sorter.sort(image, detector.detect(image, record.confidence, classes))
        found = tuple(
            Box(item.class_id, *(round(side, 6) for side in (item.x1, item.y1, item.x2, item.y2)), round(item.confidence, 4))
            for item in detections
        )
        size = (image.shape[1], image.shape[0])
        with project.lock:
            if max(sorter.class_ids.union(classes.values())) >= len(self._classes.list(project)):
                raise AppError("CLASS_NOT_FOUND", "检查到一半有类别被删除了，已经停下；请重新开始检查")
            differences = _differences(record, annotation.boxes, found, size)
            for box in annotation.boxes:
                counts = record.labels if box.class_id in record.known else record.skipped
                counts[box.class_id] = counts.get(box.class_id, 0) + 1
            record.compared += 1
            if differences:
                record.images.append(CheckedImage(
                    batch=key, name=name, size=size, checked_version=annotation.version, version=annotation.version,
                    stamp=stamp, score=round(sum(map(weight, differences)), 4), found=found, original=tuple(differences),
                    entries=[Entry(number, difference) for number, difference in enumerate(differences)],
                    next_id=len(differences),
                ))

    def _close(self, project: Project, record: CheckRecord, job: Job) -> None:
        """做完、停下、出错都到这里。一张都没看的不算检查过，上一次的结果还留着。"""
        if record.done == 0:
            return
        with project.lock:
            record.status = (
                JobStatus.FINISHED if job.result is not None
                else JobStatus.FAILED if job.error is not None else JobStatus.CANCELLED
            )
            record.error = job.error
            record.finished_at = utc_now()
            self._checks.save(project, record)

    # -- 看结果 ------------------------------------------------------------------------------

    def images(
        self, project: Project, record: CheckRecord, *, kind: LabelDifference | None = None, class_id: int | None = None,
        batch: str | None = None, open_only: bool = False, offset: int = 0, limit: int = 50,
    ) -> tuple[int, list[CheckedImage]]:
        """(符合筛选的张数, 这一页)，差得多的在前，一样的按检查的先后。标注在别处改过的，先重新比。

        kind、class_id：要有这种、涉及这一类的差异，两个都给时要是同一处。看的是检查时的差异，所以处理过的图片还在原来的
        位置；open_only：只要还有没处理的，给了 kind、class_id 时要没处理的那一处符合。
        """
        def fits(difference: Difference) -> bool:
            return (kind is None or difference.kind is kind) and (class_id is None or involves(difference, class_id))

        def wanted(image: CheckedImage) -> bool:
            if batch is not None and image.batch != batch:
                return False
            if open_only:
                return not image.gone and any(
                    entry.state is FixState.OPEN and fits(entry.difference) for entry in image.entries
                )
            return any(map(fits, image.original))

        self._catch_up(project, record)
        with project.lock:
            found = sorted(filter(wanted, record.images), key=lambda image: -image.score)
            return len(found), [replace(image) for image in found[offset : offset + limit]]

    def _catch_up(self, project: Project, record: CheckRecord) -> None:
        """标注在别处改过的（在标注页、别人、别的工具），重新比。一张一张拿锁，别人照常能保存。"""
        with project.lock:
            images = list(record.images)
        stamps = {key: self._labels.stamps(project, key) for key in {image.batch for image in images}}
        for image in images:
            stamp = stamps[image.batch].get(image.name)
            if stamp != image.stamp:
                with project.lock:
                    self._look(project, record, image)
                    image.stamp = stamp

    def _look(self, project: Project, record: CheckRecord, image: CheckedImage) -> Annotation | None:
        """要拿着 project.lock。这张图现在的标注；和上次比的时候不一样了，就重新比。不再是标好的图片是 None。"""
        annotation = None
        if not self._images.has(project, image.batch, image.name):  # 删了，或者挪到别的批次去了
            image.batch = self._images.where(project, image.name) or image.batch
        if self._images.has(project, image.batch, image.name):
            with suppress(AppError):  # 标注文件被改坏了
                annotation = self._labels.read(project, image.batch, image.name)
        if annotation is None or annotation.status is not ImageStatus.DONE:
            image.gone = True
            return None
        if image.gone or annotation.version != image.version:
            self._compare_again(record, image, annotation)
        return annotation

    @staticmethod
    def _compare_again(record: CheckRecord, image: CheckedImage, annotation: Annotation) -> None:
        """要拿着 project.lock。拿模型当时找到的框和现在的标注重新比。

        还差着的，编号和「不改」的记号都留着；改好了的不再列，按模型改过的除外：它还能撤销。改过的又差回来了，重新算没处理。
        新冒出来的排在后面。
        """
        fresh = _differences(record, annotation.boxes, image.found, image.size)
        entries = []
        for entry in image.entries:
            same = next((difference for difference in fresh if same_difference(difference, entry.difference)), None)
            if same is not None:
                fresh.remove(same)
                state = FixState.OPEN if entry.state is FixState.APPLIED else entry.state
                entries.append(Entry(entry.id, same, state))
            elif entry.state is FixState.APPLIED:
                entries.append(entry)
        entries += [Entry(number, difference) for number, difference in enumerate(fresh, start=image.next_id)]
        image.entries = entries
        image.next_id += len(fresh)
        image.version = annotation.version
        image.gone = False

    # -- 处理 --------------------------------------------------------------------------------

    def act(
        self, project: Project, name: str, *, check_id: str, action: FixAction, ids: Collection[int] | None = None
    ) -> tuple[CheckRecord, CheckedImage, Annotation]:
        """处理一张图里的几处差异。ids：哪几处，None 是能做这个动作的每一处。有一处做不了就报错，一处也不动。"""
        with project.lock:  # 读标注、写标注、改结果一口气做完：两个人同时处理同一处，后到的看得到已经处理过了
            record = self.latest(project)
            if record is None:
                raise AppError("CHECK_NOT_FOUND", "还没有检查过，请先开始检查")
            if record.id != check_id:
                raise AppError("CHECK_CONFLICT", "刚刚重新检查过，这里显示的还是上一次的结果，请看新的")
            image = next((image for image in record.images if image.name == name), None)
            if image is None:
                raise AppError("CHECK_NOT_FOUND", "这次检查的结果里没有这张图片")
            annotation = self._look(project, record, image)
            if annotation is None:
                raise AppError("CHECK_CONFLICT", "这张图已经不是标好的了（删了、跳过了，或者标注读不出来），这里没有可处理的")
            states = (FixState.APPLIED, FixState.KEPT) if action is FixAction.UNDO else (FixState.OPEN,)
            chosen = {entry.id for entry in image.entries if entry.state in states and (ids is None or entry.id in ids)}
            if ids is not None and chosen != set(ids):
                raise AppError("CHECK_CONFLICT", "刚刚有人处理过，或者标注在别处改了，所以没有动。请看一下它现在的样子")
            if action is not FixAction.KEEP:
                annotation = self._relabel(project, image, annotation, chosen, action)
            image.entries = [
                replace(entry, state=_STATE_AFTER[action]) if entry.id in chosen else entry for entry in image.entries
            ]
            if annotation.version != image.version:
                self._compare_again(record, image, annotation)
                image.stamp = None  # 列结果的时候会再看一眼这个文件
            if record.status is not JobStatus.RUNNING:  # 正在检查的，结束时一起存
                self._checks.save_image(project, record, image)
            return record, replace(image), annotation

    def _relabel(
        self, project: Project, image: CheckedImage, annotation: Annotation, chosen: Collection[int], action: FixAction
    ) -> Annotation:
        """要拿着 project.lock。按模型改这几处，或者把改过的改回去，写进标注文件。返回写好的标注。"""
        applied = {entry.id for entry in image.entries if entry.state is FixState.APPLIED}
        undoing = action is FixAction.UNDO
        touched = [entry for entry in image.entries if entry.id in chosen and (not undoing or entry.id in applied)]
        if not touched:  # 撤销的只是「不改」
            return annotation
        boxes: list[Box] | None = annotation.boxes
        for entry in touched:
            boxes = (revert_difference if undoing else apply_difference)(boxes, entry.difference)
            if boxes is None:
                raise AppError("CHECK_CONFLICT", "标注后来在别处改过，这一处说的那个框找不到了。请到「标注」页看一下这张图")
        if any(box.class_id >= len(self._classes.list(project)) for box in boxes):
            raise AppError("CLASS_NOT_FOUND", "有的框用到的类别已经不在了，请重新检查一遍")
        before = (image.before or "") if applied else self._labels.read_text(project, image.batch, image.name)
        # 全都撤销了，框和改之前的又是同一些：照原样放回去，排在第几行、几位小数都不变
        restored = undoing and applied.issubset(chosen) and _lines(boxes) == _lines(parse_label(before.encode(), image.name))
        saved = self._labels.write(
            project, image.batch, image.name, version=annotation.version, status=ImageStatus.DONE, boxes=boxes,
            text=before if restored else None,
        )
        image.before = before
        return saved

    def forget_class(self, project: Project, class_id: int) -> None:
        """类别被删了：以后新加的类别会用到同一个编号，结果里不能还留着旧的。"""
        with project.lock:
            record = self.latest(project)
            if record is None:
                return
            record.known -= {class_id}
            for counts in (record.labels, record.skipped):
                counts.pop(class_id, None)
            for image in record.images:
                image.found = tuple(box for box in image.found if box.class_id != class_id)
                image.original = tuple(item for item in image.original if not involves(item, class_id))
                image.entries = [entry for entry in image.entries if not involves(entry.difference, class_id)]
            record.images = [image for image in record.images if image.original or image.entries]
            if record.status is not JobStatus.RUNNING:
                self._checks.save(project, record)


def _differences(record: CheckRecord, boxes: Iterable[Box], found: Sequence[Box], size: tuple[int, int]) -> list[Difference]:
    known: list[Box] = []
    unknown: list[Box] = []
    for box in boxes:
        (known if box.class_id in record.known else unknown).append(box)
    return compare(known, found, iou=record.iou, same_class=class_rule(size, record.pairs), unknown=unknown)


def _summary(record: CheckRecord) -> str:
    compared = f"比了 {record.compared} 张"
    unreadable = f"；另有 {record.unreadable} 张读不出来，没有比" if record.unreadable else ""
    if not record.images:
        return f"{compared}，标注和模型全都对得上{unreadable}"
    places = sum(len(image.original) for image in record.images)
    return f"{compared}，{len(record.images)} 张和模型对不上，一共 {places} 处{unreadable}"


def _lines(boxes: Iterable[Box]) -> list[bytes]:
    """写进标注文件是哪几行，不管先后。"""
    return sorted(format_label(boxes).splitlines())
