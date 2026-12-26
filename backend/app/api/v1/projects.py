from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter

from app.api.deps import ProjectDep, StateDep
from app.bootstrap.state import ApplicationState
from app.repositories.classes import same_name
from app.core.errors import AppError
from app.repositories.projects import Project
from app.schemas.common import errors
from app.schemas.projects import (
    CountsItem,
    CreateProjectRequest,
    MissingProjectItem,
    OpenProjectRequest,
    ProjectItem,
    ProjectListResponse,
    UpdateProjectRequest,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def _item(state: ApplicationState, project: Project) -> ProjectItem:
    return ProjectItem(
        **asdict(project.info), path=str(project.root), classes=state.classes.list(project),
        counts=CountsItem(**asdict(state.catalog.counts(project))),
    )


@router.get("", response_model=ProjectListResponse, summary="全部项目和各自的进度")
def list_projects(state: StateDep) -> ProjectListResponse:
    projects, missing = state.projects.list()
    found, broken = [], [MissingProjectItem(path=str(item.path), problem=item.problem) for item in missing]
    for project in projects:
        try:
            found.append(_item(state, project))
        except AppError as exc:  # 一个项目的文件坏了，不能让别的项目也打不开
            broken.append(MissingProjectItem(path=str(project.root), problem=exc.detail))
    return ProjectListResponse(projects=found, missing=broken)


@router.post("", response_model=ProjectItem, status_code=201, summary="新建项目")
def create_project(state: StateDep, body: CreateProjectRequest) -> ProjectItem:
    repeated = next(
        (name for index, name in enumerate(body.classes) if any(same_name(name, other) for other in body.classes[:index])),
        None,
    )
    if repeated is not None:  # 先查，免得建了一半
        raise AppError("CLASS_NAME_EXISTS", f"类别「{repeated}」写了两遍")
    project = state.projects.create(body.name, body.description.strip(), body.path)
    if body.classes:
        state.classes.add(project, body.classes)
    return _item(state, project)


@router.post("/open", response_model=ProjectItem, summary="把已有的项目文件夹加进列表")
def open_project(state: StateDep, body: OpenProjectRequest) -> ProjectItem:
    return _item(state, state.projects.open_folder(body.path))


@router.get("/{project_id}", response_model=ProjectItem, summary="一个项目", responses=errors(404, 503))
def get_project(state: StateDep, project: ProjectDep) -> ProjectItem:
    return _item(state, project)


@router.patch("/{project_id}", response_model=ProjectItem, summary="改名字、说明", responses=errors(404, 503))
def update_project(state: StateDep, project: ProjectDep, body: UpdateProjectRequest) -> ProjectItem:
    state.projects.update(project, body.name, None if body.description is None else body.description.strip())
    return _item(state, project)


@router.delete(
    "/{project_id}", status_code=204, summary="移出列表",
    description="只是不再列出来，文件一个也不删；以后用「打开已有项目」加回来。", responses=errors(404, 409),
)
def remove_project(state: StateDep, project: ProjectDep) -> None:
    if any(job.active for job in state.jobs.list(project.id)):
        raise AppError("BATCH_BUSY", "这个项目还有任务在做，请等它做完或先停止")
    state.projects.remove(project)
