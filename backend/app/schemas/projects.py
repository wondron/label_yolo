from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.common import ClassName, ProjectName


class CountsItem(BaseModel):
    total: int
    pending: int
    suggested: int
    done: int
    skipped: int


class ProjectItem(BaseModel):
    id: str
    name: str
    description: str
    created_at: str
    path: str = Field(description="项目文件夹的完整路径")
    classes: list[str]
    counts: CountsItem


class MissingProjectItem(BaseModel):
    path: str
    problem: str


class ProjectListResponse(BaseModel):
    projects: list[ProjectItem]
    missing: list[MissingProjectItem] = Field(description="登记过、现在打不开的，比如在没插上的移动硬盘里")


class CreateProjectRequest(BaseModel):
    name: ProjectName
    description: str = Field("", max_length=500)
    classes: list[ClassName] = Field(default_factory=list, max_length=1000, description="按顺序，第一个的编号是 0")
    path: str | None = Field(None, max_length=1000, description="放在哪个文件夹；不填就放在默认的数据目录里")


class OpenProjectRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


class UpdateProjectRequest(BaseModel):
    name: ProjectName | None = None
    description: str | None = Field(None, max_length=500)


class SettingsResponse(BaseModel):
    """页面要知道的服务端设置。"""

    version: str
    data_dir: str
    image_extensions: list[str]
    video_extensions: list[str]
    max_image_bytes: int
    max_video_bytes: int
    default_interval_seconds: float
