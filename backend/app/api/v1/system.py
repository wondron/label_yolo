"""服务本身：活着没有、设置、登录，和看服务器上有哪些文件夹。"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.api.deps import StateDep
from app.core.constants import IMAGE_SUFFIXES, VERSION
from app.core.errors import AppError
from app.core.session import COOKIE_NAME, MAX_AGE_SECONDS
from app.repositories.places import PATH_EXAMPLE
from app.schemas.common import errors
from app.schemas.system import FolderItem, FolderResponse, LoginRequest, SessionResponse, SettingsResponse

router = APIRouter(tags=["system"])

# 一次只试一个密码，错了等一秒：没法靠一个个试把密码试出来
_one_at_a_time = asyncio.Lock()
_WRONG_PASSWORD_SECONDS = 1.0


@router.get("/health", summary="服务是不是活着")
def health(state: StateDep) -> dict[str, object]:
    return {"ok": True, "version": VERSION, "data_dir_exists": state.settings.storage.data_dir.is_dir()}


@router.get("/session", response_model=SessionResponse, summary="要不要登录、登录了没有")
def session(request: Request, state: StateDep) -> SessionResponse:
    return SessionResponse(
        required=state.sessions.required, logged_in=state.sessions.valid(request.cookies.get(COOKIE_NAME))
    )


@router.post("/login", response_model=SessionResponse, summary="用访问密码登录", responses=errors(401))
async def login(request: Request, response: Response, state: StateDep, body: LoginRequest) -> SessionResponse:
    if state.sessions.required:
        async with _one_at_a_time:
            if not state.sessions.matches(body.password):
                await asyncio.sleep(_WRONG_PASSWORD_SECONDS)
                raise AppError("PASSWORD_WRONG", "密码不对")
        response.set_cookie(
            COOKIE_NAME, state.sessions.issue(), max_age=MAX_AGE_SECONDS, httponly=True, samesite="strict",
            secure=request.url.scheme == "https",
        )
    return SessionResponse(required=state.sessions.required, logged_in=True)


@router.post("/logout", status_code=204, summary="退出登录")
def logout(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME)


@router.get("/settings", response_model=SettingsResponse, summary="页面要知道的设置")
def settings(state: StateDep) -> SettingsResponse:
    imports = state.settings.imports
    return SettingsResponse(
        version=VERSION,
        data_dir=str(state.settings.storage.data_dir),
        path_example=PATH_EXAMPLE,
        image_extensions=[suffix.lstrip(".") for suffix in IMAGE_SUFFIXES],
        video_extensions=list(imports.video_extensions),
        max_image_bytes=imports.max_image_bytes,
        max_video_bytes=imports.max_video_bytes,
        default_interval_seconds=imports.default_interval_seconds,
    )


@router.get(
    "/folders", response_model=FolderResponse, summary="看服务器上的一个文件夹里有哪些子文件夹",
    description="给页面选文件夹用。只列文件夹的名字和图片的张数；能看哪些位置由 config.yaml 的 allowed_roots 定。",
    responses=errors(403, 404),
)
def folders(state: StateDep, path: Annotated[str | None, Query(max_length=1000)] = None) -> FolderResponse:
    view = state.places.browse(path)
    return FolderResponse(
        path=view.path, parent=view.parent, images=view.images,
        folders=[FolderItem(name=name, path=folder) for name, folder in view.folders],
    )
