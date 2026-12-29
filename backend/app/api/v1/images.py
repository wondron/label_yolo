from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, Response

from app.api.deps import BatchKey, ImageName, ProjectDep, StateDep, long_list
from app.core.errors import AppError
from app.repositories.labels import Annotation, Box
from app.schemas.common import errors
from app.schemas.images import (
    AnnotationResponse,
    BoxItem,
    DeleteImagesRequest,
    DeleteImagesResponse,
    ImageListResponse,
    MoveImagesRequest,
    MoveImagesResponse,
    SaveAnnotationRequest,
)

router = APIRouter(prefix="/projects/{project_id}/images", tags=["images"])

# 图片名里有内容指纹（视频的帧是视频的指纹加帧号），同一个地址永远是同一张图
_CACHE = {"Cache-Control": "private, max-age=31536000, immutable"}


def _annotation(annotation: Annotation) -> AnnotationResponse:
    return AnnotationResponse(
        status=annotation.status, version=annotation.version,
        boxes=[BoxItem(**asdict(box)) for box in annotation.boxes],
    )


@router.get("", response_model=ImageListResponse, summary="项目的全部图片和标到哪一步", responses=errors(404, 503))
def list_images(
    request: Request, state: StateDep, project: ProjectDep,
    classes: Annotated[bool, Query(description="连每张图用到的类别一起给；要读标注文件，第一次会慢一些")] = False,
) -> Response:
    return long_list(request, {"images": [entry._asdict() for entry in state.catalog.images(project, classes=classes)]})


@router.post(
    "/delete", response_model=DeleteImagesResponse, summary="删除图片和它们的标注",
    description="不能恢复。本来就不在的忽略。视频的帧删掉以后，再上传同一个视频也不会抽回来。", responses=errors(404, 409),
)
def delete_images(state: StateDep, project: ProjectDep, body: DeleteImagesRequest) -> DeleteImagesResponse:
    refs = [(image.batch, image.name) for image in body.images]
    return DeleteImagesResponse(deleted=state.catalog.delete_images(project, refs))


@router.post(
    "/move", response_model=MoveImagesResponse, summary="把图片挪到另一批",
    description=(
        "标注一起过去，标到哪一步不变，图片名也不变。不在了的、本来就在那一批里的忽略，所以失败后可以原样再来一次。"
        "有任务正在用挪出或者挪入的批次时返回 BATCH_BUSY（409），一张也不挪。"
        "视频的帧挪走以后，再上传同一个视频也不会抽回来。"
    ),
    responses=errors(404, 409),
)
def move_images(state: StateDep, project: ProjectDep, body: MoveImagesRequest) -> MoveImagesResponse:
    refs = [(image.batch, image.name) for image in body.images]
    return MoveImagesResponse(moved=state.catalog.move_images(project, refs, body.to))


@router.get("/{key}/{name}/file", response_class=FileResponse, summary="原图", responses=errors(404))
def image_file(state: StateDep, project: ProjectDep, key: BatchKey, name: ImageName) -> FileResponse:
    return FileResponse(state.images.path(project, key, name), headers=_CACHE)


@router.get("/{key}/{name}/thumb", response_class=FileResponse, summary="缩略图", responses=errors(404))
def image_thumbnail(state: StateDep, project: ProjectDep, key: BatchKey, name: ImageName) -> FileResponse:
    return FileResponse(state.images.thumbnail(project, key, name), headers=_CACHE)


@router.get("/{key}/{name}/annotation", response_model=AnnotationResponse, summary="读标注", responses=errors(404, 409))
def read_annotation(state: StateDep, project: ProjectDep, key: BatchKey, name: ImageName) -> AnnotationResponse:
    state.images.path(project, key, name)
    return _annotation(state.labels.read(project, key, name))


@router.put(
    "/{key}/{name}/annotation", response_model=AnnotationResponse, summary="保存标注",
    description="整个换掉。version 用读到的那个；从那以后文件被别人改过就返回 ANNOTATION_CONFLICT（409），不会覆盖。",
    responses=errors(404, 409),
)
def save_annotation(
    state: StateDep, project: ProjectDep, key: BatchKey, name: ImageName, body: SaveAnnotationRequest
) -> AnnotationResponse:
    with project.lock:  # 检查和写入之间，图片和类别都不能没了
        state.images.path(project, key, name)
        class_count = len(state.classes.list(project))
        if any(box.class_id >= class_count for box in body.boxes):
            raise AppError("CLASS_NOT_FOUND", "有的框用了不存在的类别，请刷新页面后重试")
        saved = state.labels.write(
            project, key, name, version=body.version, status=body.status,
            boxes=[Box(**box.model_dump()) for box in body.boxes],
        )
    return _annotation(saved)
