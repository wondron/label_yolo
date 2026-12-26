"""各接口共用的参数和回应。"""

from __future__ import annotations

import gzip
import json
from typing import Annotated

from fastapi import Depends, Path, Query, Request, Response

from app.bootstrap.state import ApplicationState
from app.core.constants import KEY_PATTERN
from app.repositories.projects import Project


def _state(request: Request) -> ApplicationState:
    return request.app.state.runtime


StateDep = Annotated[ApplicationState, Depends(_state)]


def _project(state: StateDep, project_id: Annotated[str, Path(pattern=r"^[0-9a-f]{8}$")]) -> Project:
    return state.projects.get(project_id)


ProjectDep = Annotated[Project, Depends(_project)]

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


def long_list(request: Request, content: dict[str, list[dict]]) -> Response:
    """几万条的列表。不让 pydantic 逐条检查（要一秒多），压缩后再发：3 万张图从 3 MB 变成 400 KB，远程打开差很多。"""
    body = json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    headers = {"Vary": "Accept-Encoding"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        body = gzip.compress(body, compresslevel=1)
        headers["Content-Encoding"] = "gzip"
    return Response(body, media_type="application/json", headers=headers)
