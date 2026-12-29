from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

from app.core.constants import CLASSIFIER_MIN_SIDE_MAX, CLASSIFIER_MIN_SIDE_MIN, CLASSIFIER_THRESHOLD_DIGITS
from app.core.enums import ClassifierKind
from app.schemas.images import Key

ClassId = Annotated[int, Field(ge=0)]
MinSide = Annotated[int, Field(ge=CLASSIFIER_MIN_SIDE_MIN, le=CLASSIFIER_MIN_SIDE_MAX)]
Threshold = Annotated[
    float, Field(ge=0, le=1, allow_inf_nan=False), AfterValidator(lambda value: round(value, CLASSIFIER_THRESHOLD_DIGITS))
]


class BoxPairItem(BaseModel):
    base: int = Field(description="原来的类别")
    picked: int = Field(description="挑出来的类别")


class CheckResultItem(BaseModel):
    threshold: float
    base_right: int = Field(description="原来的类别认对几个；总数减去它，就是被错挑的")
    picked_right: int = Field(description="挑出来的类别认对几个")


class TrainingItem(BaseModel):
    trained_at: str
    train_images: int
    val_images: int
    train_boxes: BoxPairItem = Field(description="用了多少个框训练")
    val_boxes: BoxPairItem = Field(description="留了多少个框检验，没有拿来训练")
    current: CheckResultItem = Field(description="按现在的阈值检验的结果")
    table: list[CheckResultItem] = Field(description="几个阈值下的检验结果，阈值从小到大")
    warning: str | None = Field(description="训练好了，但有件事应该让人知道，比如检验的图片里缺一类")


class ClassifierItem(BaseModel):
    name: str = Field(description="两个类别的编号，比如 0-1；类别改名它也不变")
    kind: ClassifierKind
    base_class: int = Field(description="从哪个类别里挑")
    picked_class: int = Field(description="挑出来算哪个类别")
    enabled: bool = Field(description="自动标注时用它。训练好了才真的会用，见 problem")
    threshold: float = Field(description="0～1，模型有大于它的把握，才算挑出来的类别")
    min_side: int = Field(description="框的短边不到这么多像素，不拿来训练，自动标注时也不判")
    flip: bool = Field(description="训练时把小图随机左右翻。两个类别本身分左右的（比如朝左、朝右）要关掉")
    created_at: str
    problem: str | None = Field(description="自动标注时用不了它的原因，比如还没训练；能用是 null")
    training: TrainingItem | None = Field(description="上一次训练的情况；还没训练是 null")


class ClassifierListResponse(BaseModel):
    classifiers: list[ClassifierItem]
    training_problem: str | None = Field(description="这个后端训练不了分类器的原因，比如没装 PyTorch；能训练是 null")


class CreateClassifierRequest(BaseModel):
    base_class: ClassId
    picked_class: ClassId


class UpdateClassifierRequest(BaseModel):
    """没写的不改。"""

    enabled: bool | None = None
    threshold: Threshold | None = None


class TrainRequest(BaseModel):
    batches: list[Key] | None = Field(None, min_length=1, max_length=10_000, description="用哪几批图片；不写就是全部")
    min_side: MinSide | None = Field(None, description="不写就用这个分类器现在的")
    flip: bool | None = Field(None, description="不写就用这个分类器现在的")


class BoxCountItem(BaseModel):
    total: int = Field(description="标好的框")
    large: int = Field(description="其中短边不小于 min_side 的，训练用得上的只有这些")


class BatchBoxesItem(BaseModel):
    batch: str
    base: BoxCountItem
    picked: BoxCountItem


class BoxCountsResponse(BaseModel):
    min_side: int
    needed: int = Field(description="每个类别至少要有这么多个够大的框，才能训练")
    batches: list[BatchBoxesItem]
