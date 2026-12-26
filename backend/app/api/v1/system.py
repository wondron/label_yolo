from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import StateDep
from app.core.constants import IMAGE_SUFFIXES, VERSION
from app.schemas.projects import SettingsResponse

router = APIRouter(tags=["system"])


@router.get("/health", summary="服务是不是活着")
def health(state: StateDep) -> dict[str, object]:
    return {"ok": True, "version": VERSION, "data_dir_exists": state.settings.storage.data_dir.is_dir()}


@router.get("/settings", response_model=SettingsResponse, summary="页面要知道的设置")
def settings(state: StateDep) -> SettingsResponse:
    imports = state.settings.imports
    return SettingsResponse(
        version=VERSION,
        data_dir=str(state.settings.storage.data_dir),
        image_extensions=[suffix.lstrip(".") for suffix in IMAGE_SUFFIXES],
        video_extensions=list(imports.video_extensions),
        max_image_bytes=imports.max_image_bytes,
        max_video_bytes=imports.max_video_bytes,
        default_interval_seconds=imports.default_interval_seconds,
    )
