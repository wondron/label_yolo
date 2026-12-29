from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field

from app.core.enums import SplitMode
from app.schemas.images import Key


class SubsetItem(BaseModel):
    images: int
    backgrounds: int = Field(description="一个框也没有的（负样本）")
    boxes: dict[int, int] = Field(description="类别编号 -> 框数")


class ExportItem(BaseModel):
    name: str
    path: str
    created_at: str
    split: SplitMode
    val_ratio: float
    classes: list[str]
    train: SubsetItem
    val: SubsetItem
    merged: dict[str, str] = Field(description="并掉的类别 -> 并进了哪个类别，都是名字；没有合并过是空的")


class ExportListResponse(BaseModel):
    exports: list[ExportItem]


class StartExportRequest(BaseModel):
    batches: list[Key] = Field(min_length=1, max_length=10_000)
    split: SplitMode
    val_ratio: Annotated[float, Field(ge=0.01, le=0.5, allow_inf_nan=False)]
    merge_classes: dict[Annotated[int, Field(ge=0)], Annotated[int, Field(ge=0)]] = Field(
        default_factory=dict, max_length=1000,
        description="把哪个类别并进哪个类别（都是编号），只影响导出来的数据集。并掉的类别不要了，后面类别的编号往前挪",
    )
