from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path

from app.api.deps import ProjectDep, StateDep
from app.schemas.classes import (
    AddClassesRequest,
    ClassItem,
    ClassListResponse,
    ClassUsageItem,
    ClassUsageResponse,
    RenameClassRequest,
)
from app.schemas.common import errors

router = APIRouter(prefix="/projects/{project_id}/classes", tags=["classes"])

ClassId = Annotated[int, Path(ge=0)]


def _response(names: list[str]) -> ClassListResponse:
    return ClassListResponse(classes=[ClassItem(id=index, name=name) for index, name in enumerate(names)])


@router.get("", response_model=ClassListResponse, summary="全部类别", responses=errors(404, 409))
def list_classes(state: StateDep, project: ProjectDep) -> ClassListResponse:
    return _response(state.classes.list(project))


@router.get("/usage", response_model=ClassUsageResponse, summary="每个类别有多少个框", responses=errors(404, 409))
def class_usage(state: StateDep, project: ProjectDep) -> ClassUsageResponse:
    done, others = state.catalog.class_boxes(project)
    return ClassUsageResponse(classes=[
        ClassUsageItem(id=index, name=name, done_boxes=done[index], other_boxes=others[index])
        for index, name in enumerate(state.classes.list(project))
    ])


@router.post("", response_model=ClassListResponse, status_code=201, summary="加类别，加在最后", responses=errors(404, 409))
def add_classes(state: StateDep, project: ProjectDep, body: AddClassesRequest) -> ClassListResponse:
    return _response(state.classes.add(project, body.names))


@router.patch("/{class_id}", response_model=ClassListResponse, summary="改名", responses=errors(404, 409))
def rename_class(state: StateDep, project: ProjectDep, class_id: ClassId, body: RenameClassRequest) -> ClassListResponse:
    return _response(state.classes.rename(project, class_id, body.name))


@router.delete(
    "/{class_id}", response_model=ClassListResponse, summary="删除最后一个类别",
    description="标注里存的是编号，删中间的会让后面全错位，所以只能删最后一个，而且要没有框在用。用到它的分类器一起删掉。",
    responses=errors(404, 409),
)
def delete_class(state: StateDep, project: ProjectDep, class_id: ClassId) -> ClassListResponse:
    with project.lock:  # 数完到删掉之间，不能有人用它画了新的框
        done, others = state.catalog.class_boxes(project)
        names = state.classes.remove_last(project, class_id, done[class_id] + others[class_id])
        state.auto_label.forget_class(project, class_id)
        state.box_classifiers.forget_class(project, class_id)
        state.label_check.forget_class(project, class_id)
    return _response(names)
