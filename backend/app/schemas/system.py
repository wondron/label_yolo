from __future__ import annotations

from pydantic import BaseModel, Field


class SettingsResponse(BaseModel):
    """页面要知道的服务端设置。"""

    version: str
    data_dir: str
    path_example: str = Field(description="服务器上的路径长什么样，填路径的地方拿它举例")
    image_extensions: list[str]
    video_extensions: list[str]
    max_image_bytes: int
    max_video_bytes: int
    default_interval_seconds: float


class SessionResponse(BaseModel):
    required: bool = Field(description="要不要登录")
    logged_in: bool


class LoginRequest(BaseModel):
    password: str = Field(max_length=500)


class FolderItem(BaseModel):
    name: str
    path: str


class FolderResponse(BaseModel):
    path: str | None = Field(description="null 是最上面一层，列的是能从哪儿开始看")
    parent: str | None = Field(description="上一层；空字符串是回到最上面那张列表，null 是上面没有了")
    folders: list[FolderItem]
    images: int = Field(description="直接放在这个文件夹里的图片数，不算子文件夹")
