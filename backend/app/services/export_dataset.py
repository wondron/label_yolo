"""把标好的图片导出成一个标准的 YOLO 数据集，拷到哪台机器都能直接训练。

    exports/<名字>/
      data.yaml                      类别和两个子集的位置，全是相对路径
      classes.txt                    每行一个类别
      images/train  images/val       图片
      labels/train  labels/val       标注
      summary.json                   这次导出了多少，给页面看的
"""

from __future__ import annotations

import json
import os
import random
import shutil
import threading
import zipfile
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import TypeVar

import yaml

from app.core.enums import ImageStatus, JobKind, SplitMode
from app.core.errors import AppError
from app.repositories.batches import BatchesRepository
from app.repositories.classes import ClassesRepository
from app.repositories.files import read_file
from app.repositories.images import ImagesRepository
from app.repositories.labels import LabelsRepository, format_label
from app.repositories.naming import slugify
from app.repositories.projects import Project, utc_now
from app.workers.jobs import Job, JobManager

T = TypeVar("T")

_SEED = 0  # 图片不变，每次分出来的训练集和验证集就不变
_SUMMARY = "summary.json"
_ZIP_CHUNK = 2**20
_TRAINER_CACHE = ".cache"  # 训练过以后，ultralytics 在 labels/ 里留下的；记的是这台机器上的路径，拷到别处没有用


@dataclass(slots=True)
class SubsetStats:
    images: int = 0
    backgrounds: int = 0  # 一个框也没有的
    boxes: dict[int, int] = field(default_factory=dict)  # 类别编号 -> 框数


@dataclass(frozen=True, slots=True)
class ExportSummary:
    name: str
    created_at: str
    split: SplitMode
    val_ratio: float
    classes: list[str]
    train: SubsetStats
    val: SubsetStats
    merged: dict[str, str] = field(default_factory=dict)  # 并掉的类别 -> 并进了哪个类别，都是名字


# -- 合并类别 --------------------------------------------------------------------------------


def merge_classes(classes: Sequence[str], merge: Mapping[int, int]) -> tuple[list[str], list[int]]:
    """merge：哪个类别并进哪个类别。返回 (剩下的类别, 每个原来的编号现在是几)：并掉的没有了，后面的往前挪。"""
    for source, target in merge.items():
        if max(source, target) >= len(classes):
            raise AppError("CLASS_NOT_FOUND", "要合并的类别里有不存在的，请刷新页面后重选")
        if source == target:
            raise AppError("MERGE_INVALID", f"「{classes[source]}」不能并进它自己")
        if target in merge:
            raise AppError(
                "MERGE_INVALID",
                f"「{classes[source]}」要并进「{classes[target]}」，可是「{classes[target]}」自己也要并掉。请直接选最后留下的那个类别",
            )
    kept = [class_id for class_id in range(len(classes)) if class_id not in merge]
    numbers = {class_id: index for index, class_id in enumerate(kept)}
    return (
        [classes[class_id] for class_id in kept],
        [numbers[merge.get(class_id, class_id)] for class_id in range(len(classes))],
    )


# -- 划分 ------------------------------------------------------------------------------------


def split_images(batches: Sequence[Sequence[T]], mode: SplitMode, val_ratio: float) -> tuple[list[T], list[T]]:
    """(训练, 验证)，两边都至少有一张。batches：每一批的图片，按顺序。"""
    groups = [list(images) for images in batches if images]
    total = sum(map(len, groups))
    if total < 2:
        raise AppError("EXPORT_EMPTY", "至少要有 2 张标好的图片，才分得出训练集和验证集")
    if mode is SplitMode.RANDOM:
        return _split_random([image for images in groups for image in images], val_ratio)
    if mode is SplitMode.BATCH:
        return _split_by_batch(groups, total, val_ratio)
    return _split_tails(groups, val_ratio)


def _split_random(images: list[T], val_ratio: float) -> tuple[list[T], list[T]]:
    count = min(max(round(len(images) * val_ratio), 1), len(images) - 1)
    chosen = set(random.Random(_SEED).sample(range(len(images)), count))
    return (
        [image for index, image in enumerate(images) if index not in chosen],
        [image for index, image in enumerate(images) if index in chosen],
    )


def _split_tails(groups: list[list[T]], val_ratio: float) -> tuple[list[T], list[T]]:
    """val_ratio 最大 0.5，每一批都会有开头的部分留给训练。"""
    tails = [round(len(images) * val_ratio) for images in groups]
    if not any(tails):  # 每一批都很短：从最长的那批拿一张
        tails[max(range(len(groups)), key=lambda index: len(groups[index]))] = 1
    train = [image for images, tail in zip(groups, tails) for image in images[: len(images) - tail]]
    val = [image for images, tail in zip(groups, tails) for image in images[len(images) - tail :]]
    if not train:  # 每批都只有一两张，全被拿去验证了
        train, val = val[:-1], val[-1:]
    return train, val


def _split_by_batch(groups: list[list[T]], total: int, val_ratio: float) -> tuple[list[T], list[T]]:
    if len(groups) < 2:
        raise AppError("EXPORT_EMPTY", "按批次划分至少要有 2 批标好的图片；只有一批的话，请换一种划分方式")
    order = list(range(len(groups)))
    random.Random(_SEED).shuffle(order)
    target = total * val_ratio
    chosen: set[int] = set()
    count = 0
    for index in order:
        closer = abs(count + len(groups[index]) - target) < abs(count - target)
        if closer and len(chosen) < len(groups) - 1:
            chosen.add(index)
            count += len(groups[index])
    if not chosen:  # 每一批都比要的多得多：拿最小的那批
        chosen.add(min(order, key=lambda index: len(groups[index])))
    return (
        [image for index, images in enumerate(groups) if index not in chosen for image in images],
        [image for index, images in enumerate(groups) if index in chosen for image in images],
    )


# -- 打包 ------------------------------------------------------------------------------------


class _Sink:
    """zipfile 往这里写，写完就被取走发给浏览器：不用先在磁盘上放一份 zip。"""

    def __init__(self) -> None:
        self._data = bytearray()

    def write(self, data: bytes) -> int:
        self._data += data
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = bytes(self._data)
        self._data.clear()
        return data


def zip_folder(folder: Path) -> Iterator[bytes]:
    """整个文件夹打成 zip，边打边给。图片本来就压缩过，只存不压，快得多。"""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as archive:  # type: ignore[arg-type]
        for path in sorted(folder.rglob("*")):
            if not path.is_file() or path.name == _SUMMARY or path.suffix == _TRAINER_CACHE:
                continue
            entry = zipfile.ZipInfo.from_file(path, f"{folder.name}/{path.relative_to(folder).as_posix()}", strict_timestamps=False)
            with path.open("rb") as source, archive.open(entry, "w") as target:
                while chunk := source.read(_ZIP_CHUNK):
                    target.write(chunk)
                    yield sink.take()
    yield sink.take()


# -- 导出 ------------------------------------------------------------------------------------


class ExportDataset:
    def __init__(
        self, batches: BatchesRepository, images: ImagesRepository, labels: LabelsRepository,
        classes: ClassesRepository, jobs: JobManager,
    ) -> None:
        self._batches = batches
        self._images = images
        self._labels = labels
        self._classes = classes
        self._jobs = jobs
        self._naming = threading.Lock()  # 起名字用的，见 start

    def start(
        self, project: Project, *, keys: Sequence[str], mode: SplitMode, val_ratio: float, merge: Mapping[int, int]
    ) -> Job:
        """merge：把哪个类别并进哪个类别，只影响导出来的。该报的错在这里就报：没有类别、没有标好的图片、分不出来。"""
        classes = self._classes.list(project)
        if not classes:
            raise AppError("EXPORT_EMPTY", "项目还没有类别，请先加类别再标注")
        merge_classes(classes, merge)
        keys = list(dict.fromkeys(keys))
        train, val = split_images([self._done(project, key) for key in keys], mode, val_ratio)
        # 起好名字到交上去，中间不能插进来另一次导出，不然两次会起成同一个。
        # 不用 project.lock：正在挪图片时它一直被占着，那时要马上回「这批图片正在用」，不能等到挪完
        with self._naming:
            name = self._free_name(project)
            return self._jobs.submit(Job(
                kind=JobKind.EXPORT, project_id=project.id, title="导出", subject=name,
                work=lambda job: self._run(project, name, mode, val_ratio, merge, train, val, job),
                batches=frozenset(keys), total=len(train) + len(val),
            ))

    def _free_name(self, project: Project) -> str:
        """<项目名>_<年月日_时分秒>，同一秒里已经有了就在后面加编号：_2、_3……要拿着 _naming，到任务交上去为止。"""
        base = f"{slugify(project.info.name, fallback='dataset')}_{datetime.now():%Y%m%d_%H%M%S}"
        # 在排队的、正在写的也算有了。先看任务再看文件夹：反过来的话，正好在这中间写完的那个，两边都看不到
        coming = {job.subject for job in self._jobs.list(project.id) if job.kind is JobKind.EXPORT and job.active}
        names = (base if n == 1 else f"{base}_{n}" for n in range(1, 10_000))
        return next(name for name in names if name not in coming and not (project.exports_dir / name).exists())

    def _done(self, project: Project, key: str) -> list[tuple[str, str]]:
        self._batches.get(project, key)
        states = self._labels.scan(project, key)
        return [
            (key, name) for name in self._images.list(project, key)
            if name in states and states[name].status is ImageStatus.DONE
        ]

    def _run(
        self, project: Project, name: str, mode: SplitMode, val_ratio: float, merge: Mapping[int, int],
        train: list[tuple[str, str]], val: list[tuple[str, str]], job: Job,
    ) -> str:
        before = self._classes.list(project)
        classes, numbers = merge_classes(before, merge)
        # 先写在临时文件夹里，全部写完再改成正式的名字：看得到的导出一定是完整的
        work = project.exports_dir / f".{name}.tmp"
        try:
            stats = {
                subset: self._write_subset(project, work, subset, images, numbers, job)
                for subset, images in (("train", train), ("val", val))
            }
            content = {"train": "images/train", "val": "images/val", "names": dict(enumerate(classes))}
            (work / "data.yaml").write_text(
                yaml.safe_dump(content, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n"
            )
            (work / "classes.txt").write_text("".join(f"{item}\n" for item in classes), encoding="utf-8", newline="\n")
            merged = {before[source]: before[target] for source, target in merge.items()}
            summary = asdict(ExportSummary(name, utc_now(), mode, val_ratio, classes, stats["train"], stats["val"], merged))
            if not merged:
                del summary["merged"]
            (work / _SUMMARY).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(work, project.exports_dir / name)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        return f"训练 {stats['train'].images} 张，验证 {stats['val'].images} 张"

    def _write_subset(
        self, project: Project, work: Path, subset: str, images: list[tuple[str, str]], numbers: Sequence[int], job: Job
    ) -> SubsetStats:
        """numbers：项目里的每个类别编号，导出来是几。"""
        images_dir, labels_dir = work / "images" / subset, work / "labels" / subset
        images_dir.mkdir(parents=True)
        labels_dir.mkdir(parents=True)
        stats = SubsetStats()
        boxes: Counter[int] = Counter()
        for key, name in images:
            job.check()
            annotation = self._labels.read(project, key, name)
            unknown = next((box.class_id for box in annotation.boxes if box.class_id >= len(numbers)), None)
            if unknown is not None:
                raise AppError(
                    "LABEL_FILE_INVALID", f"{name} 的标注用到了类别编号 {unknown}，但项目只有 {len(numbers)} 个类别"
                )
            found = [replace(box, class_id=numbers[box.class_id]) for box in annotation.boxes]
            source = self._images.path(project, key, name)
            self._link(source, images_dir / source.name)
            (labels_dir / f"{name}.txt").write_bytes(format_label(found))
            stats.images += 1
            stats.backgrounds += not found
            boxes.update(box.class_id for box in found)
            job.done += 1
        stats.boxes = dict(sorted(boxes.items()))
        return stats

    @staticmethod
    def _link(source: Path, target: Path) -> None:
        """硬链接：不占地方，也快。图片存下来就不再改，所以两边共用一份没有问题。做不了就复制。"""
        try:
            os.link(source, target)
        except OSError:
            shutil.copyfile(source, target)

    # -- 导出过的 --------------------------------------------------------------------------

    def list(self, project: Project) -> list[ExportSummary]:
        """最近的在前。"""
        found = []
        for path in project.exports_dir.glob(f"*/{_SUMMARY}"):
            if path.parent.name.startswith("."):
                continue
            try:
                data = json.loads(read_file(path).decode("utf-8"))
                for subset in ("train", "val"):
                    counts = data[subset]
                    boxes = {int(class_id): count for class_id, count in counts["boxes"].items()}
                    data[subset] = SubsetStats(counts["images"], counts["backgrounds"], boxes)
                found.append(ExportSummary(**{**data, "name": path.parent.name, "split": SplitMode(data["split"])}))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue  # 被人改坏了：不列出来，文件还在
        return sorted(found, key=lambda summary: (summary.created_at, summary.name), reverse=True)

    def folder(self, project: Project, name: str) -> Path:
        folder = project.exports_dir / name
        if not (folder / _SUMMARY).is_file():
            raise AppError("EXPORT_NOT_FOUND", "没有这次导出，可能已被删除")
        return folder

    def delete(self, project: Project, name: str) -> None:
        """只删导出的这一份，项目里的图片和标注不动。"""
        shutil.rmtree(self.folder(project, name))
