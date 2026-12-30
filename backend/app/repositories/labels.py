"""标注文件，就是 YOLO 训练用的那种。

    labels/<批次>/<图片>.txt    每个框一行：类别 中心x 中心y 宽 高，按图片的宽高归一化
    labels/<批次>/<图片>.skip   这张跳过
    labels/<批次>/<图片>.auto   模型找到、还没人看过的框：比上面多一列置信度

没有 .txt 是还没标；空的 .txt 是看过了，图里没有目标（负样本）。跳过的图片，画过的框留在 .txt 里，取消跳过就回来了。
模型的框只在既没有 .txt 也没有 .skip 时才算数，确认以后变成 .txt。它单独一个文件，读标注的程序（包括训练）就不会把
它当成人标的。
"""

from __future__ import annotations

import hashlib
import math
import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from app.core.enums import ImageStatus
from app.core.errors import AppError
from app.repositories.files import atomic_write, copy_file, read_file, remove_file
from app.repositories.projects import Project

# .txt 的 (修改时间, 大小)，和有没有跳过标记：三样都没变，标注就没变
LabelStamp = tuple[int, int, bool]


@dataclass(frozen=True, slots=True)
class Box:
    """左上角 (x1, y1) 和右下角 (x2, y2)，是占图片宽高的比例。"""

    class_id: int
    x1: float
    y1: float
    x2: float
    y2: float
    confidence: float | None = None  # 只有模型标的才有


@dataclass(frozen=True, slots=True)
class Annotation:
    status: ImageStatus
    boxes: list[Box]
    # .txt 或 .skip 一变它就变，不管是谁改的。保存时要说明改的是哪一版，免得盖掉别人的
    version: str


@dataclass(frozen=True, slots=True)
class LabelState:
    """列目录就能知道的；class_ids 要读文件，没读就是 None。"""

    status: ImageStatus
    has_boxes: bool
    class_ids: tuple[int, ...] | None = None  # 每个框一个，会重复


def format_label(boxes: Iterable[Box], *, confidence: bool = False) -> bytes:
    """6 位小数：在 4K 的图上不到百分之一个像素。"""
    lines = []
    for box in boxes:
        values = [(box.x1 + box.x2) / 2, (box.y1 + box.y2) / 2, box.x2 - box.x1, box.y2 - box.y1]
        if confidence and box.confidence is not None:
            values.append(box.confidence)
        lines.append(" ".join([str(box.class_id), *(f"{value:.6f}" for value in values)]) + "\n")
    return "".join(lines).encode("ascii")


def box_from_line(parts: list[str], columns: tuple[int, ...]) -> Box | None:
    """标注文件的一行；不成样子返回 None。"""
    if len(parts) not in columns:
        return None
    try:
        class_number, cx, cy, width, height, *rest = (float(part) for part in parts)
    except ValueError:
        return None
    if not all(map(math.isfinite, (class_number, cx, cy, width, height, *rest))):
        return None
    if class_number < 0 or not class_number.is_integer() or width <= 0 or height <= 0:
        return None
    # 别的工具取整时会超出图片一点点，拉回来；超出更多的就不是这张图里的框了
    x1, y1, x2, y2 = cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2
    if min(x1, y1) < -0.01 or max(x2, y2) > 1.01:
        return None
    x1, y1, x2, y2 = max(x1, 0.0), max(y1, 0.0), min(x2, 1.0), min(y2, 1.0)
    if x1 >= x2 or y1 >= y2:
        return None
    return Box(int(class_number), x1, y1, x2, y2, min(max(rest[0], 0.0), 1.0) if rest else None)


def parse_label(data: bytes, source: str, *, confidence: bool = False) -> list[Box]:
    """严格地读：看不懂就报错，绝不能当成空的再被保存覆盖掉。"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError("LABEL_FILE_INVALID", f"标注文件 {source} 不是文本文件") from exc
    boxes = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        box = box_from_line(line.split(), (5, 6) if confidence else (5,))
        if box is None:
            raise AppError(
                "LABEL_FILE_INVALID",
                f"标注文件 {source} 第 {number} 行不是「类别 中心x 中心y 宽 高」，怕覆盖掉有用的内容，请先改好或删掉这个文件",
            )
        boxes.append(box)
    return boxes


def _class_ids(data: bytes) -> tuple[int, ...]:
    """只看每行第一列，看不懂的行略过：这只用来筛选和计数，一个坏文件不能让整个列表打不开。"""
    found = []
    for line in data.decode("utf-8-sig", errors="replace").splitlines():
        first = line.split(maxsplit=1)[:1]
        if first and first[0].isascii() and first[0].isdigit():
            found.append(int(first[0]))
    return tuple(found)


def _version(label: bytes | None, skipped: bool) -> str:
    content = b"none" if label is None else b"file:" + label
    return hashlib.sha256(content + (b":skip" if skipped else b"")).hexdigest()[:16]


class LabelsRepository:
    def read(self, project: Project, key: str, name: str) -> Annotation:
        label_path, skip_path, auto_path = self._paths(project, key, name)
        label, skipped = self._read_files(label_path, skip_path)
        if label is None and not skipped:
            boxes = self._read_suggestion(auto_path)
            status = ImageStatus.SUGGESTED if boxes else ImageStatus.PENDING
            return Annotation(status, boxes, _version(None, False))
        return self._annotation(label, skipped, label_path.name)

    def read_text(self, project: Project, key: str, name: str) -> str:
        """.txt 里原原本本的内容：别的工具写的小数位数、空行都在。没有这个文件就是空的。"""
        try:
            return read_file(self._paths(project, key, name)[0]).decode("utf-8")
        except FileNotFoundError:
            return ""

    def write(
        self, project: Project, key: str, name: str, *, version: str, status: ImageStatus, boxes: list[Box],
        durable: bool = True, text: str | None = None,
    ) -> Annotation:
        """换掉这张图的标注；从 version 之后文件被别人改过就不写。

        durable=False：成批导入时用，不等每个文件都写进磁盘，快几十倍；断电最多重新导入一次。
        text：.txt 原来的内容，和 boxes 是一回事。撤销改动时照它写，和改之前一个字节不差。
        """
        label_path, skip_path, auto_path = self._paths(project, key, name)
        with project.lock:
            label, skipped = self._read_files(label_path, skip_path)
            if _version(label, skipped) != version:
                # 上一次其实写成了，只是断网没收到回应，又来存一遍：已经是要的样子，不算冲突
                wanted = format_label(boxes) if status is ImageStatus.DONE or boxes else None
                same = (label, skipped) == (wanted, status is ImageStatus.SKIPPED)
                if not same or status not in (ImageStatus.DONE, ImageStatus.SKIPPED):
                    raise AppError("ANNOTATION_CONFLICT", "这张图的标注已经在别的窗口或工具里改过了，请重新加载后再改")
            label_path.parent.mkdir(exist_ok=True)
            # 跳过标记最先写、最后删：写到一半停了，跳过的图片也绝不会混进数据集
            if status is ImageStatus.SKIPPED:
                skip_path.touch()
            if status is ImageStatus.SUGGESTED:  # 撤销了一次确认
                atomic_write(auto_path, format_label(boxes, confidence=True), durable=durable)
            if status is ImageStatus.DONE or (status is ImageStatus.SKIPPED and boxes):
                label = format_label(boxes) if text is None else text.encode("utf-8")
                atomic_write(label_path, label, durable=durable)
            else:
                label = None
                remove_file(label_path)
            if status is not ImageStatus.SKIPPED:
                remove_file(skip_path)
            if status is not ImageStatus.SUGGESTED:
                remove_file(auto_path)  # 人已经拿了主意
            if status in (ImageStatus.PENDING, ImageStatus.SUGGESTED):
                return Annotation(status, boxes, _version(None, False))
            return self._annotation(label, status is ImageStatus.SKIPPED, label_path.name)

    def delete(self, project: Project, key: str, name: str) -> None:
        """这张图的全部标注文件，要拿着 project.lock。跳过标记最后删，理由同上。"""
        label_path, skip_path, auto_path = self._paths(project, key, name)
        for path in (auto_path, label_path, skip_path):
            remove_file(path)

    def names(self, project: Project, key: str) -> set[str]:
        """哪些图片有标注文件，哪一种都算。图片可能已经不在这一批了。"""
        try:
            files = os.listdir(project.labels_dir / key)
        except FileNotFoundError:
            return set()
        return {file.rpartition(".")[0] for file in files}

    def copy(self, project: Project, key: str, name: str, to: str) -> None:
        """在 to 这一批里也放一份一模一样的标注文件。要拿着 project.lock，那边要有文件夹、没有这张图的标注。"""
        for source, target in zip(self._paths(project, key, name), self._paths(project, to, name)):
            if source.exists():
                copy_file(source, target)

    # -- 模型标的框 ----------------------------------------------------------------------------

    def suggest(self, project: Project, key: str, name: str, boxes: list[Box]) -> bool:
        """换掉模型对这张图的建议。人已经标过或跳过了就什么也不改，返回 False。"""
        label_path, skip_path, auto_path = self._paths(project, key, name)
        with project.lock:
            if label_path.exists() or skip_path.exists():
                return False
            if boxes:
                auto_path.parent.mkdir(exist_ok=True)
                atomic_write(auto_path, format_label(boxes, confidence=True))
            else:
                remove_file(auto_path)
            return True

    @staticmethod
    def _read_suggestion(path: Path) -> list[Box]:
        try:
            return parse_label(read_file(path), path.name, confidence=True)
        except FileNotFoundError:
            return []

    # -- 一整批 --------------------------------------------------------------------------------

    def scan(self, project: Project, key: str, *, classes: bool = False) -> dict[str, LabelState]:
        """图片名 -> 标到哪一步，列一次目录得到；不在里面的就是还没标。

        classes：连每个框的类别一起给。要读标注文件，但没变过的不会重读。
        """
        found: dict[str, dict[str, os.DirEntry[str]]] = {".txt": {}, ".skip": {}, ".auto": {}}
        try:
            with os.scandir(project.labels_dir / key) as entries:
                for entry in entries:
                    stem, dot, suffix = entry.name.rpartition(".")
                    if dot + suffix in found:
                        found[dot + suffix][stem] = entry
        except FileNotFoundError:
            return {}
        labels, skipped, suggested = found[".txt"], found[".skip"], found[".auto"]

        def state(status: ImageStatus, entry: os.DirEntry[str] | None) -> LabelState:
            if entry is None:
                return LabelState(status, False, () if classes else None)
            return LabelState(status, entry.stat().st_size > 0, self._cached_ids(project, entry) if classes else None)

        states = {
            name: state(ImageStatus.SKIPPED if name in skipped else ImageStatus.DONE, labels.get(name))
            for name in labels.keys() | skipped.keys()
        }
        for name, entry in suggested.items():
            if name not in states and entry.stat().st_size > 0:
                states[name] = state(ImageStatus.SUGGESTED, entry)
        return states

    def stamps(self, project: Project, key: str) -> dict[str, LabelStamp]:
        """图片名 -> 它的 .txt 现在什么样，没有 .txt 的不在里面。列一次目录得到：哪几张的标注变过，不用打开就知道。"""
        found: dict[str, tuple[int, int]] = {}
        skipped = set()
        try:
            with os.scandir(project.labels_dir / key) as entries:
                for entry in entries:
                    stem, _, suffix = entry.name.rpartition(".")
                    if suffix == "txt":
                        stat = entry.stat()
                        found[stem] = (stat.st_mtime_ns, stat.st_size)
                    elif suffix == "skip":
                        skipped.add(stem)
        except FileNotFoundError:
            return {}
        return {name: (*stamp, name in skipped) for name, stamp in found.items()}

    @staticmethod
    def _cached_ids(project: Project, entry: os.DirEntry[str]) -> tuple[int, ...]:
        stat = entry.stat()
        cached = project.label_cache.get(entry.path)
        if cached is not None and cached[:2] == (stat.st_mtime_ns, stat.st_size):
            return cached[2]
        try:
            ids = _class_ids(read_file(Path(entry.path)))
        except FileNotFoundError:  # 列目录之后被删掉了
            return ()
        project.label_cache[entry.path] = (stat.st_mtime_ns, stat.st_size, ids)
        return ids

    # -- 文件 ----------------------------------------------------------------------------------

    @staticmethod
    def _paths(project: Project, key: str, name: str) -> tuple[Path, Path, Path]:
        directory = project.labels_dir / key
        return directory / f"{name}.txt", directory / f"{name}.skip", directory / f"{name}.auto"

    @staticmethod
    def _read_files(label_path: Path, skip_path: Path) -> tuple[bytes | None, bool]:
        try:
            label = read_file(label_path)
        except FileNotFoundError:
            label = None
        return label, skip_path.exists()

    @staticmethod
    def _annotation(label: bytes | None, skipped: bool, source: str) -> Annotation:
        boxes = [] if label is None else parse_label(label, source)
        return Annotation(ImageStatus.SKIPPED if skipped else ImageStatus.DONE, boxes, _version(label, skipped))
