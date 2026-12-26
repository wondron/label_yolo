from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field

from app.core.constants import CONFIDENCE_MAX, CONFIDENCE_MIN
from app.schemas.images import BoxItem, Key

Confidence = Annotated[float, Field(ge=CONFIDENCE_MIN, le=CONFIDENCE_MAX, allow_inf_nan=False)]
ClassMap = Annotated[
    dict[str, Annotated[int, Field(ge=0)]], Field(max_length=2000, description="模型的类别名 -> 项目的类别编号")
]


class ModelItem(BaseModel):
    name: str
    size_bytes: int
    added_at: str
    classes: list[str]
    problem: str | None = Field(description="用不了的原因")


class ChoicesItem(BaseModel):
    model: str | None
    confidence: float
    class_map: dict[str, int]


class AutoLabelResponse(BaseModel):
    models: list[ModelItem]
    choices: ChoicesItem = Field(description="上次选的")


class DetectRequest(BaseModel):
    model: Key
    confidence: Confidence
    class_map: ClassMap = Field(default_factory=dict)


class StartAutoLabelRequest(BaseModel):
    model: Key
    confidence: Confidence
    class_map: ClassMap = Field(min_length=1)
    batches: list[Key] = Field(min_length=1, max_length=10_000)


class DetectResponse(BaseModel):
    device: str
    boxes: list[BoxItem]


class SuggestionsRequest(BaseModel):
    batches: list[Key] = Field(min_length=1, max_length=10_000)


class SuggestionsResponse(BaseModel):
    images: int
