from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field

from app.core.constants import CHECK_IOU, CHECK_IOU_MAX, CHECK_IOU_MIN
from app.core.enums import FixAction, FixState, JobStatus, LabelDifference
from app.schemas.auto_label import Confidence
from app.schemas.images import BoxItem, ImageItem, Key


class CheckedClassItem(BaseModel):
    class_id: int
    labels: int = Field(description="比过多少个它的标注框")
    missing: int = Field(description="模型找到了这一类，标注里没有的，几处")
    extra: int = Field(description="标注了这一类，模型没找到的，几处")
    wrong: int = Field(description="标注是这一类，模型说是别的类，几处")
    shifted: int = Field(description="都是这一类，但没对齐的，几处")


class SkippedClassItem(BaseModel):
    class_id: int
    boxes: int = Field(description="有多少个它的标注框没比")


class LabelCheckItem(BaseModel):
    id: str = Field(description="每检查一次换一个，处理差异时带回来")
    status: JobStatus
    model: str
    confidence: float
    iou: float
    device: str | None
    batches: list[str]
    total: int = Field(description="一共要比多少张")
    done: int = Field(description="看过多少张")
    compared: int = Field(description="其中真的比了的；开始以后又跳过的、改成没标的不比")
    unreadable: int = Field(description="图片或标注读不出来，没有比的")
    differing: int = Field(description="和模型对不上的有多少张")
    open: int = Field(description="对不上的里面，还有没处理的有多少张")
    counts: dict[LabelDifference, int] = Field(description="检查时每种差异各几处，处理以后也不变")
    classes: list[CheckedClassItem] = Field(description="按类别分开数的，只有出现过的类别")
    skipped: list[SkippedClassItem] = Field(description="模型标不出来的类别，它们的标注框不比")
    error: str | None = Field(description="没做完就出错的原因")
    started_at: str
    finished_at: str | None


class LabelCheckResponse(BaseModel):
    check: LabelCheckItem | None = Field(description="最近一次检查；没检查过是 null。新的一次比完第一张才换成新的")


class StartLabelCheckRequest(BaseModel):
    model: Key
    confidence: Confidence
    iou: float = Field(CHECK_IOU, ge=CHECK_IOU_MIN, le=CHECK_IOU_MAX, allow_inf_nan=False, description="重叠到多少才算对上")
    batches: list[Key] = Field(min_length=1, max_length=10_000)


class DifferenceItem(BaseModel):
    id: int = Field(description="在这张图里的编号，处理时用它指这一处，重新比过也不变")
    state: FixState
    kind: LabelDifference
    label: BoxItem | None = Field(description="标注的框；漏标的是 null")
    found: BoxItem | None = Field(description="模型的框，带置信度；多标的是 null")
    iou: float | None = Field(description="两个框的重叠；只有一个框时是 null")


class CheckedImageItem(BaseModel):
    batch: str
    name: str
    width: int
    height: int
    score: float = Field(description="检查时差多少，列表按它从大到小排。各处加起来：漏标、类别不同按置信度，多标算 1，没对齐按 1 减重叠")
    changed: bool = Field(description="检查以后标注变过")
    gone: bool = Field(description="不再是标好的图片（删了、跳过了，或者标注读不出来），没有可处理的")
    differences: list[DifferenceItem] = Field(description="还差着的，和按模型改过的；在别处改好了的不再列，所以可能是空的")


class CheckedImagesResponse(BaseModel):
    check: str | None = Field(description="是哪一次检查的；没检查过是 null")
    total: int = Field(description="符合筛选的有多少张")
    offset: int
    open: int = Field(description="不管筛选，还有没处理的有多少张")
    images: list[CheckedImageItem]


class FixRequest(BaseModel):
    check: str = Field(max_length=64, description="看的是哪一次检查的结果；已经重新检查过就不动")
    action: FixAction
    differences: list[Annotated[int, Field(ge=0)]] | None = Field(
        None, min_length=1, max_length=5000, description="哪几处；不写就是能做这个动作的每一处"
    )


class FixResponse(BaseModel):
    image: CheckedImageItem
    check: LabelCheckItem
    listed: ImageItem = Field(description="图片列表里这一张现在是什么样")
