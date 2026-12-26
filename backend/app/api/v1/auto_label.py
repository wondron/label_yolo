from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request
from starlette.requests import ClientDisconnect

from app.api.deps import FILE_BODY, BatchKey, FileName, ImageName, ProjectDep, StateDep, declared_size
from app.core.errors import AppError
from app.schemas.auto_label import (
    AutoLabelResponse,
    ChoicesItem,
    ChoicesRequest,
    DetectResponse,
    ModelItem,
    StartAutoLabelRequest,
    SuggestionsRequest,
    SuggestionsResponse,
)
from app.schemas.common import errors
from app.schemas.images import BoxItem
from app.schemas.jobs import JobItem, job_item
from app.services.auto_label import ModelView

router = APIRouter(prefix="/projects/{project_id}", tags=["auto-label"])


def _model(view: ModelView) -> ModelItem:
    return ModelItem(
        name=view.file.name, size_bytes=view.file.size_bytes, added_at=view.file.added_at, classes=view.classes,
        problem=view.problem,
    )


@router.get("/auto-label", response_model=AutoLabelResponse, summary="有哪些模型，选了什么", responses=errors(404))
def get_auto_label(state: StateDep, project: ProjectDep) -> AutoLabelResponse:
    return AutoLabelResponse(
        models=[_model(view) for view in state.auto_label.models(project)],
        choices=ChoicesItem(**asdict(state.auto_label.choices(project))),
    )


@router.put(
    "/auto-label", status_code=204, summary="记住选的模型、置信度和类别对应",
    description="只是记住，不开始标。", responses=errors(404),
)
def save_choices(state: StateDep, project: ProjectDep, body: ChoicesRequest) -> None:
    state.auto_label.save_choices(project, model=body.model, confidence=body.confidence, class_map=body.class_map)


@router.post(
    "/models", response_model=ModelItem, status_code=201, summary="上传一个 ONNX 模型",
    description="请求体就是文件本身。要的是 ultralytics 导出的目标检测模型，用不了的当场拒绝。",
    responses=errors(400, 413, 415, 503, 507), openapi_extra=FILE_BODY,
)
async def upload_model(request: Request, state: StateDep, project: ProjectDep, name: FileName) -> ModelItem:
    try:
        return _model(await state.auto_label.add_model(
            project, file_name=name, declared_size=declared_size(request), body=request.stream()
        ))
    except ClientDisconnect as exc:
        raise AppError("BAD_REQUEST", f"上传中断：{name}") from exc


@router.delete("/models/{name}", status_code=204, summary="删除模型", responses=errors(404))
def delete_model(state: StateDep, project: ProjectDep, name: ImageName) -> None:
    state.auto_label.delete_model(project, name)


@router.post(
    "/auto-label", response_model=JobItem, status_code=202, summary="让模型标这几批图片",
    description="在后台做。只标人还没标过、没跳过的；标出的框要等人确认，确认前不会导出。", responses=errors(404, 409),
)
def start_auto_label(state: StateDep, project: ProjectDep, body: StartAutoLabelRequest) -> JobItem:
    return job_item(state.auto_label.start(
        project, model=body.model, confidence=body.confidence, class_map=body.class_map, keys=body.batches
    ))


@router.post(
    "/images/{key}/{name}/detect", response_model=DetectResponse, summary="让模型标这一张",
    description="只返回找到的框，什么也不写，由页面放进画布再照常保存。",
    responses=errors(404, 503),
)
def detect_image(
    state: StateDep, project: ProjectDep, key: BatchKey, name: ImageName, body: ChoicesRequest
) -> DetectResponse:
    found = state.auto_label.detect_image(
        project, key, name, model=body.model, confidence=body.confidence, class_map=body.class_map
    )
    return DetectResponse(device=found.device, boxes=[BoxItem(**asdict(box)) for box in found.boxes])


@router.post("/suggestions/confirm", response_model=SuggestionsResponse, summary="这几批里待确认的全部确认", responses=errors(404, 409))
def confirm_suggestions(state: StateDep, project: ProjectDep, body: SuggestionsRequest) -> SuggestionsResponse:
    return SuggestionsResponse(images=state.auto_label.confirm(project, body.batches))


@router.post("/suggestions/clear", response_model=SuggestionsResponse, summary="这几批里待确认的全部不要", responses=errors(404))
def clear_suggestions(state: StateDep, project: ProjectDep, body: SuggestionsRequest) -> SuggestionsResponse:
    return SuggestionsResponse(images=state.auto_label.clear(project, body.batches))
