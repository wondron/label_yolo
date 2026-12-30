"""标注质检：用模型把标好的图片再跑一遍，列出和标注对不上的，逐处按模型改、不改、撤销。"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import ImageName, ProjectDep, StateDep
from app.core.constants import KEY_PATTERN
from app.core.enums import LabelDifference
from app.repositories.label_checks import CheckedImage, CheckRecord
from app.repositories.labels import Box
from app.schemas.common import errors
from app.schemas.images import BoxItem, ImageItem
from app.schemas.jobs import JobItem, job_item
from app.schemas.label_check import (
    CheckedClassItem,
    CheckedImageItem,
    CheckedImagesResponse,
    DifferenceItem,
    FixRequest,
    FixResponse,
    LabelCheckItem,
    LabelCheckResponse,
    SkippedClassItem,
    StartLabelCheckRequest,
)
from app.services.label_check import count

router = APIRouter(prefix="/projects/{project_id}/label-check", tags=["label-check"])


def _check(record: CheckRecord) -> LabelCheckItem:
    status = record.status  # 先读：读的过程中做完的，下一次再看到做完
    numbers = count(record)
    return LabelCheckItem(
        id=record.id, status=status, model=record.model, confidence=record.confidence, iou=record.iou, device=record.device,
        batches=list(record.batches), total=record.total, done=record.done, compared=record.compared,
        unreadable=record.unreadable, differing=len(record.images), open=numbers.open,
        counts={kind: numbers.kinds[kind] for kind in LabelDifference},
        classes=[
            CheckedClassItem(
                class_id=class_id, labels=record.labels.get(class_id, 0),
                missing=kinds[LabelDifference.MISSING], extra=kinds[LabelDifference.EXTRA],
                wrong=kinds[LabelDifference.CLASS], shifted=kinds[LabelDifference.SHIFTED],
            )
            for class_id, kinds in sorted(numbers.classes.items())
        ],
        skipped=[SkippedClassItem(class_id=class_id, boxes=boxes) for class_id, boxes in sorted(record.skipped.items())],
        error=record.error, started_at=record.started_at, finished_at=record.finished_at,
    )


def _box(box: Box | None) -> BoxItem | None:
    return box and BoxItem(**asdict(box))


def _image(image: CheckedImage) -> CheckedImageItem:
    width, height = image.size
    return CheckedImageItem(
        batch=image.batch, name=image.name, width=width, height=height, score=image.score,
        changed=image.gone or image.version != image.checked_version, gone=image.gone,
        differences=[] if image.gone else [
            DifferenceItem(
                id=entry.id, state=entry.state, kind=entry.difference.kind, label=_box(entry.difference.label),
                found=_box(entry.difference.found), iou=entry.difference.iou,
            )
            for entry in image.entries
        ],
    )


@router.get(
    "", response_model=LabelCheckResponse, summary="最近一次检查的设置和汇总",
    description="做到哪儿了看任务。正在检查时反复读，看得到已经比出来的。", responses=errors(404),
)
def get_label_check(state: StateDep, project: ProjectDep) -> LabelCheckResponse:
    record = state.label_check.latest(project)
    return LabelCheckResponse(check=record and _check(record))


@router.post(
    "", response_model=JobItem, status_code=202, summary="用模型检查这几批标好的图片",
    description=(
        "在后台做，一个标注文件都不动。只比标好的图片，没有框的负样本也算。走的是自动标注那条路：类别对应用自动标注记着的那一份，"
        "没选过的按同名；开着的分类器也用上。模型标不出来的类别不比。一个项目同时只能有一次，只留最近一次的结果。"
    ),
    responses=errors(404, 409),
)
def start_label_check(state: StateDep, project: ProjectDep, body: StartLabelCheckRequest) -> JobItem:
    return job_item(state.label_check.start(
        project, model=body.model, confidence=body.confidence, iou=body.iou, keys=body.batches
    ))


@router.get(
    "/images", response_model=CheckedImagesResponse, summary="和模型对不上的图片，差得多的在前",
    description=(
        "kind 和 class_id 都给时，要有同一处差异两样都符合。看的是检查时的差异，所以处理过的图片还在原来的位置；"
        "open_only 只列还有没处理的。标注在检查以后改过的，先拿模型当时找到的框重新比。"
    ),
    responses=errors(404),
)
def list_checked_images(
    state: StateDep, project: ProjectDep,
    kind: Annotated[LabelDifference | None, Query(description="只要有这种差异的")] = None,
    class_id: Annotated[int | None, Query(ge=0, description="只要差异涉及这一类的：标注的框或者模型的框是它")] = None,
    batch: Annotated[str | None, Query(pattern=KEY_PATTERN, description="只要这一批的")] = None,
    open_only: Annotated[bool, Query(description="只要还有没处理的")] = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 24,
) -> CheckedImagesResponse:
    record = state.label_check.latest(project)
    if record is None:
        return CheckedImagesResponse(check=None, total=0, offset=offset, open=0, images=[])
    total, images = state.label_check.images(
        project, record, kind=kind, class_id=class_id, batch=batch, open_only=open_only, offset=offset, limit=limit
    )
    return CheckedImagesResponse(
        check=record.id, total=total, offset=offset, open=count(record).open, images=[_image(image) for image in images]
    )


@router.post(
    "/images/{name}", response_model=FixResponse, summary="处理一张图里的几处差异",
    description=(
        "apply 按模型的改标注：漏标的加上模型的框，多标的删掉，类别不同的只改类别，没对齐的换成模型的框。keep 是看过了不改，只记在"
        "结果里。undo 撤销这两种，全都撤销以后标注文件和原来一个字节不差。"
        "刚有人处理过、标注在别处改了，或者已经重新检查过，返回 CHECK_CONFLICT（409），什么都不改。"
    ),
    responses=errors(404, 409),
)
def fix_differences(state: StateDep, project: ProjectDep, name: ImageName, body: FixRequest) -> FixResponse:
    record, image, annotation = state.label_check.act(
        project, name, check_id=body.check, action=body.action, ids=body.differences
    )
    return FixResponse(
        image=_image(image), check=_check(record),
        listed=ImageItem(
            batch=image.batch, name=image.name, status=annotation.status, has_boxes=bool(annotation.boxes),
            class_ids=sorted({box.class_id for box in annotation.boxes}),
        ),
    )
