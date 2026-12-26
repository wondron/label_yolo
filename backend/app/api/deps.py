"""各接口共用的参数。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Path, Query, Request

from app.bootstrap.state import ApplicationState
from app.repositories.projects import Project
from app.schemas.images import KEY_PATTERN


def _state(request: Request) -> ApplicationState:
    return request.app.state.runtime


StateDep = Annotated[ApplicationState, Depends(_state)]


def _project(state: StateDep, project_id: Annotated[str, Path(pattern=r"^[0-9a-f]{8}$")]) -> Project:
    return state.projects.get(project_id)


ProjectDep = Annotated[Project, Depends(_project)]

# 这两个会成为文件路径的一部分：只许有字母（任何文字）、数字、_ 和 -，所以绝不会跑到项目外面去
BatchKey = Annotated[str, Path(pattern=KEY_PATTERN, description="批次")]
ImageName = Annotated[str, Path(pattern=KEY_PATTERN, description="图片名，不含扩展名")]

FileName = Annotated[str, Query(min_length=1, max_length=255, description="原来的文件名")]


def declared_size(request: Request) -> int | None:
    """请求头里写的文件大小。"""
    text = request.headers.get("content-length", "")
    return int(text) if text.isdigit() else None


# 请求体就是文件本身的接口，在文档里这样写
FILE_BODY = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}
