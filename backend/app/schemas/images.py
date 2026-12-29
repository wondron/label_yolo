from __future__ import annotations

from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from app.core.constants import BATCH_NAME_MAX, KEY_PATTERN
from app.core.enums import BatchKind, ImageStatus, UnknownClasses
from app.schemas.jobs import JobItem

_Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


def _batch_name(text: str) -> str:
    text = " ".join(text.split())
    if not text:
        raise ValueError("不能为空")
    return text


BatchName = Annotated[str, Field(max_length=BATCH_NAME_MAX), AfterValidator(_batch_name)]
Key = Annotated[str, Field(pattern=KEY_PATTERN)]


class VideoItem(BaseModel):
    width: int
    height: int
    fps: float
    duration_seconds: float
    interval_seconds: float
    complete: bool = Field(description="该抽的帧都抽完了；没抽完时把同一个视频再上传一次会接着抽")
    warning: str | None


class BatchItem(BaseModel):
    key: str
    name: str
    kind: BatchKind
    created_at: str
    video: VideoItem | None


class BatchListResponse(BaseModel):
    batches: list[BatchItem]


class BatchNameRequest(BaseModel):
    name: BatchName


class UploadedVideoResponse(BaseModel):
    batch: str
    job: JobItem


class ImportFolderRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    unknown_classes: UnknownClasses = Field(UnknownClasses.ADD, description="项目里没有的类别：加进来，或者不要这些框")


class StoredImageResponse(BaseModel):
    batch: str
    name: str
    duplicate: bool = Field(description="项目里已经有内容一样的图片，没有再存一份；batch 和 name 说的是原来那张")


class ImageItem(BaseModel):
    batch: str
    name: str
    status: ImageStatus
    has_boxes: bool
    class_ids: list[int] | None = Field(description="用到了哪些类别；请求里没要就是 null")


class ImageListResponse(BaseModel):
    images: list[ImageItem]


class ImageRef(BaseModel):
    batch: Key
    name: Key


_ImageRefs = Annotated[list[ImageRef], Field(min_length=1, max_length=100_000)]


class DeleteImagesRequest(BaseModel):
    images: _ImageRefs


class DeleteImagesResponse(BaseModel):
    deleted: int


class MoveImagesRequest(BaseModel):
    images: _ImageRefs
    to: Key = Field(description="挪到哪一批")


class MoveImagesResponse(BaseModel):
    moved: int = Field(description="真的挪了几张；不在了的、本来就在那一批里的不算")


class BoxItem(BaseModel):
    class_id: int = Field(ge=0)
    x1: _Fraction
    y1: _Fraction
    x2: _Fraction
    y2: _Fraction
    confidence: _Fraction | None = Field(None, description="只有模型标的才有")

    @model_validator(mode="after")
    def _has_area(self) -> Self:
        if self.x1 >= self.x2 or self.y1 >= self.y2:
            raise ValueError("框的左上角要在右下角的左上方")
        return self


class AnnotationResponse(BaseModel):
    status: ImageStatus
    version: str = Field(description="保存时原样带回来；期间文件被别人改过就不会保存")
    boxes: list[BoxItem]


class SaveAnnotationRequest(BaseModel):
    version: str = Field(max_length=64)
    status: ImageStatus
    boxes: list[BoxItem] = Field(max_length=5000)

    @model_validator(mode="after")
    def _fits(self) -> Self:
        if self.status is ImageStatus.PENDING and self.boxes:
            raise ValueError("没标过的图片不能有框")
        if self.status is ImageStatus.SUGGESTED and (
            not self.boxes or any(box.confidence is None for box in self.boxes)
        ):
            raise ValueError("待确认的框要带置信度")
        return self
