"""所有接口共用的约定。失败时的响应见 app.core.errors；时间都是 UTC 的 ISO 8601。"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel

from app.core.constants import CLASS_NAME_MAX, PROJECT_NAME_MAX


def _one_line(limit: int):
    def check(text: str) -> str:
        text = " ".join(text.split())  # 换行会把 classes.txt 的行号弄乱
        if not text:
            raise ValueError("不能为空")
        if len(text) > limit:
            raise ValueError(f"最多 {limit} 个字")
        return text

    return AfterValidator(check)


ClassName = Annotated[str, _one_line(CLASS_NAME_MAX)]
ProjectName = Annotated[str, _one_line(PROJECT_NAME_MAX)]


class ErrorResponse(BaseModel):
    ok: bool = False
    error: str
    detail: str
    trace_id: str


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """接口文档里列出可能的失败。"""
    return {status: {"model": ErrorResponse} for status in statuses}
