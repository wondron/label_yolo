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


class ExportListResponse(BaseModel):
    exports: list[ExportItem]


class StartExportRequest(BaseModel):
    batches: list[Key] = Field(min_length=1, max_length=10_000)
    split: SplitMode
    val_ratio: Annotated[float, Field(ge=0.01, le=0.5, allow_inf_nan=False)]
