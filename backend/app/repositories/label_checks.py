"""label_check.jsonl：最近一次标注质检的结果，和人对每一处做了什么。

一行一个 JSON。第一行是这次检查的设置和数字，接着和模型对不上的图片一张一行，检查结束时一起写好。以后每处理一张图，就把它
现在的样子添在末尾，同一张图以后面的为准：几千张图的结果有好几兆，每点一下都整个重写的话，人要等。
"""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import Field, SkipValidation, TypeAdapter

from app.core.constants import KEY_PATTERN
from app.core.enums import FixState, JobStatus, LabelDifference
from app.repositories.files import append_line, atomic_write, read_file
from app.repositories.labels import Box, LabelStamp
from app.repositories.projects import Project, utc_now

logger = logging.getLogger("label_check")

Key = Annotated[str, Field(pattern=KEY_PATTERN)]  # 会拿它拼成路径


@dataclass(frozen=True, slots=True)
class Difference:
    """一张图里，标注和模型对不上的一处。"""

    kind: LabelDifference
    label: Box | None  # 标注的框；漏标的没有
    found: Box | None  # 模型的框，带置信度；多标的没有
    iou: float | None = None  # 两个框的重叠；只有一个框时没有


@dataclass(frozen=True, slots=True)
class Entry:
    """一处差异，和人对它做了什么。"""

    id: int  # 在这张图里不变，页面用它指这一处
    difference: Difference
    state: FixState = FixState.OPEN


@dataclass(slots=True, eq=False)
class CheckedImage:
    """一张和模型对不上的图片。检查的线程只往结果里加；加进去以后，只在 project.lock 下改。"""

    batch: Key  # 现在在哪一批：图片会挪，名字不变
    name: Key
    size: tuple[int, int]  # (宽, 高)，像素
    checked_version: str  # 检查时标注的版本
    version: str  # 最近一次比的时候标注的版本
    stamp: LabelStamp | None  # 那时标注文件的大小和修改时间：没变就不用打开来看
    score: float  # 检查时差多少，越大越值得先看。以后不变：处理到一半，列表的顺序不会跳
    found: tuple[Box, ...]  # 模型找到的全部框：标注改了以后，拿它重新比
    original: tuple[Difference, ...]  # 检查时的差异：汇总，和按种类、类别筛选都看它
    entries: list[Entry]  # 现在的：还差着的，和处理过的
    next_id: int
    gone: bool = False  # 不再是标好的图片（删了、跳过了，或者标注读不出来）：这里没有可处理的
    before: str | None = None  # 按模型改之前，标注文件的原样：全都撤销以后放回去，一个字节不差

    @property
    def open(self) -> bool:
        """还有没处理的。"""
        return not self.gone and any(entry.state is FixState.OPEN for entry in self.entries)


@dataclass(frozen=True, slots=True)
class UnjudgedPair:
    """检查时开着的一个分类器：短边不到 min_side 像素的框它不判，所以这两个类别在小框上当成同一类。"""

    base: int
    picked: int
    min_side: int


@dataclass(slots=True, eq=False)
class CheckRecord:
    """一次检查。"""

    model: str
    confidence: float  # 模型低于它的框不算
    iou: float  # 两个框重叠到这个程度才算对上了
    batches: tuple[Key, ...]
    total: int  # 一共要比多少张
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: JobStatus = JobStatus.RUNNING
    started_at: str = field(default_factory=utc_now)
    finished_at: str | None = None
    error: str | None = None
    device: str | None = None  # GPU 或 CPU
    done: int = 0  # 看过多少张
    compared: int = 0  # 其中真的比了的。开始以后又跳过的、改成没标的不比
    unreadable: int = 0  # 图片或标注读不出来，没有比的
    known: frozenset[int] = frozenset()  # 模型（加上分类器）标得出来的类别：只比它们的框
    pairs: tuple[UnjudgedPair, ...] = ()
    labels: dict[int, int] = field(default_factory=dict)  # 类别 -> 比过多少个它的标注框
    skipped: dict[int, int] = field(default_factory=dict)  # 标不出来的类别 -> 有多少个它的标注框没比
    images: list[CheckedImage] = field(default_factory=list)  # 对不上的图片，按比到的先后
    stored: bool = False  # 文件里存的就是这一次。不写进文件
    # 数到哪儿了：(数的是哪一份 images, 数了前几张, 类别 -> 每种差异各几处)，见 services.label_check.count。不写进文件
    tally: Annotated[tuple[list[CheckedImage], int, dict[int, Counter[LabelDifference]]] | None, SkipValidation] = None


@dataclass(frozen=True, slots=True)
class _Head:
    """第一行。"""

    format: Literal[1]
    images: int  # 接着多少行是检查结束时写的：少一行、坏一行都不行。再往后是处理的时候添的
    check: CheckRecord


_HEAD = TypeAdapter(_Head)
_IMAGE = TypeAdapter(CheckedImage)


class LabelChecksRepository:
    """改、存都要拿着 project.lock。"""

    def load(self, project: Project) -> CheckRecord | None:
        """没检查过，或者文件读不懂，都是 None：重新检查一次就有了。"""
        path = project.label_check_file
        try:
            first, *lines = read_file(path).split(b"\n")
            head = _HEAD.validate_json(first)
            record = head.check
            record.stored = True
            if len(lines) < head.images:
                raise ValueError("后面少了几行")
            record.images = [_IMAGE.validate_json(line) for line in lines[: head.images]]
        except FileNotFoundError:
            return None
        except ValueError as exc:
            logger.warning("%s 读不出来，当作没检查过：%s", path, exc)
            return None
        places = {image.name: index for index, image in enumerate(record.images)}
        for line in filter(None, lines[head.images :]):
            try:
                image = _IMAGE.validate_json(line)
            except ValueError as exc:  # 写到一半断了电：只丢这一下
                logger.warning("%s 里有一行读不出来，跳过：%s", path, exc)
                continue
            if image.name in places:
                record.images[places[image.name]] = image
        return record

    def save(self, project: Project, record: CheckRecord) -> None:
        """整个重写。"""
        head = _HEAD.dump_json(_Head(1, len(record.images), record), exclude={"check": {"images", "stored", "tally"}})
        lines = [head, *(_IMAGE.dump_json(image) for image in record.images)]
        atomic_write(project.label_check_file, b"\n".join(lines) + b"\n", durable=True)
        record.stored = True

    def save_image(self, project: Project, record: CheckRecord, image: CheckedImage) -> None:
        """只有这一张变了。"""
        if not record.stored:  # 检查结束时没存成，文件里还是上一次的：不能往它后面添
            self.save(project, record)
            return
        try:
            append_line(project.label_check_file, _IMAGE.dump_json(image))
        except FileNotFoundError:  # 有人把文件删了
            self.save(project, record)
