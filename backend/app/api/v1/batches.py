"""把图片弄进项目，和管理已经进来的一批批图片。"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Annotated

from fastapi import APIRouter, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from app.api.deps import FILE_BODY, BatchKey, FileName, ProjectDep, StateDep, declared_size
from app.core.constants import INTERVAL_MAX_SECONDS, INTERVAL_MIN_SECONDS
from app.core.errors import AppError
from app.repositories.batches import BatchRecord
from app.schemas.common import errors
from app.schemas.images import (
    BatchItem,
    BatchListResponse,
    BatchNameRequest,
    ImportFolderRequest,
    StoredImageResponse,
    UploadedVideoResponse,
    VideoItem,
)
from app.schemas.jobs import JobItem, job_item
from app.schemas.projects import CountsItem
from app.services.catalog import BatchView, Counts
from app.services.uploads import receive_bytes

router = APIRouter(prefix="/projects/{project_id}", tags=["batches"])


def _item(view: BatchView) -> BatchItem:
    record = asdict(view.record)
    video = record.pop("video")
    return BatchItem(
        **record, counts=CountsItem(**asdict(view.counts)), cover=view.cover,
        video=video and VideoItem(**{name: video[name] for name in VideoItem.model_fields}),
    )


def _empty(record: BatchRecord) -> BatchItem:
    return _item(BatchView(record, Counts(), None))


@router.get("/batches", response_model=BatchListResponse, summary="全部批次和各自的进度", responses=errors(404, 503))
def list_batches(state: StateDep, project: ProjectDep) -> BatchListResponse:
    return BatchListResponse(batches=[_item(view) for view in state.catalog.batches(project)])


@router.post("/batches", response_model=BatchItem, status_code=201, summary="建一批，用来放上传的图片")
def create_batch(state: StateDep, project: ProjectDep, body: BatchNameRequest) -> BatchItem:
    return _empty(state.import_images.create_batch(project, body.name))


@router.patch("/batches/{key}", status_code=204, summary="改批次的名字", responses=errors(404))
def rename_batch(state: StateDep, project: ProjectDep, key: BatchKey, body: BatchNameRequest) -> None:
    with project.lock:
        state.batches.save(project, replace(state.batches.get(project, key), name=body.name))


@router.delete(
    "/batches/{key}", status_code=204, summary="删除一批图片和它们的标注",
    description="不能恢复。有任务正在用这批图片时返回 BATCH_BUSY（409）。你电脑上原来的文件不受影响。", responses=errors(404, 409),
)
def delete_batch(state: StateDep, project: ProjectDep, key: BatchKey) -> None:
    state.catalog.delete_batch(project, key)


@router.post(
    "/batches/{key}/images", response_model=StoredImageResponse, status_code=201, summary="上传一张图片",
    description="请求体就是图片文件本身。项目里已经有内容一样的图片时不再存一份，所以失败后可以整批重传。",
    responses=errors(400, 404, 413, 415), openapi_extra=FILE_BODY,
)
async def upload_image(
    request: Request, state: StateDep, project: ProjectDep, key: BatchKey, name: FileName
) -> StoredImageResponse:
    try:
        data = await receive_bytes(request.stream(), limit=state.settings.imports.max_image_bytes)
    except ClientDisconnect as exc:  # 没有人看这个响应，只是让日志里别出现一大段堆栈
        raise AppError("BAD_REQUEST", f"上传中断：{name}") from exc
    stored = await run_in_threadpool(state.import_images.store, project, key, name, data)
    return StoredImageResponse(**asdict(stored))


@router.post(
    "/videos", response_model=UploadedVideoResponse, status_code=202, summary="上传一个视频并抽帧",
    description=(
        "请求体就是视频文件本身。收完先检查能不能解码，然后排队抽帧，马上返回；进度看任务。"
        "同一个视频再上传一次只补缺的帧，已有的帧和标注不动：可以用来接着抽，或者换更小的间隔。"
    ),
    responses=errors(400, 409, 413, 415, 507), openapi_extra=FILE_BODY,
)
async def upload_video(
    request: Request, state: StateDep, project: ProjectDep, name: FileName,
    interval_seconds: Annotated[
        float, Query(ge=INTERVAL_MIN_SECONDS, le=INTERVAL_MAX_SECONDS, allow_inf_nan=False, description="隔几秒抽一帧")
    ],
) -> UploadedVideoResponse:
    try:
        record, job = await state.import_video.receive(
            project, file_name=name, interval_seconds=interval_seconds, declared_size=declared_size(request),
            body=request.stream(),
        )
    except ClientDisconnect as exc:
        raise AppError("BAD_REQUEST", f"上传中断：{name}") from exc
    return UploadedVideoResponse(batch=record.key, job=job_item(job))


@router.post(
    "/folder", response_model=JobItem, status_code=202, summary="从本机的文件夹导入图片和 YOLO 标注",
    description="在后台做，图片是复制进来的，原来的文件夹不动。", responses=errors(404),
)
def import_folder(state: StateDep, project: ProjectDep, body: ImportFolderRequest) -> JobItem:
    return job_item(state.import_folder.start(project, body.path, body.unknown_classes))
