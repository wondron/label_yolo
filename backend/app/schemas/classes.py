from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.common import ClassName


class ClassItem(BaseModel):
    id: int = Field(description="YOLO 的类别编号，就是 classes.txt 的行号，从 0 开始")
    name: str


class ClassUsageItem(ClassItem):
    done_boxes: int = Field(description="标好的图片里有多少个框")
    other_boxes: int = Field(description="跳过的图片里、和模型标的没确认的，有多少个框")


class ClassListResponse(BaseModel):
    classes: list[ClassItem]


class ClassUsageResponse(BaseModel):
    classes: list[ClassUsageItem]


class AddClassesRequest(BaseModel):
    names: list[ClassName] = Field(min_length=1, max_length=1000)


class RenameClassRequest(BaseModel):
    name: ClassName
