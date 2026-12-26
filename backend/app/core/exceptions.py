"""所有失败都变成同一种响应，见 app.core.errors。没有别的地方自己拼错误 JSON。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.errors import INTERNAL_DETAIL, AppError, code_for_status, storage_error
from app.core.middleware import trace_id_of

logger = logging.getLogger("api")


def error_response(
    request: Request, code: str, detail: str, status: int, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    body = {"ok": False, "error": code, "detail": detail, "trace_id": trace_id_of(request)}
    return JSONResponse(body, status_code=status, headers=dict(headers or {}))


def _where(request: Request) -> str:
    return f"{request.method} {request.url.path} | trace_id={trace_id_of(request)}"


def _explain(entry: Mapping[str, Any]) -> str:
    """校验失败的一条：哪个字段、为什么。"""
    place = ".".join(str(part) for part in entry.get("loc") or () if part not in ("body", "query", "path"))
    return f"{place}：{entry.get('msg')}" if place else str(entry.get("msg"))


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def on_app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.info("%s：%s | %s", exc.code, exc.detail, _where(request))
        return error_response(request, exc.code, exc.detail, exc.http_status)

    @app.exception_handler(OSError)
    async def on_os_error(request: Request, exc: OSError) -> JSONResponse:
        logger.error("读写文件出错 | %s", _where(request), exc_info=exc)
        failure = storage_error(exc)
        return error_response(request, failure.code, failure.detail, failure.http_status)

    @app.exception_handler(HTTPException)
    async def on_http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return error_response(request, code_for_status(exc.status_code), str(exc.detail), exc.status_code, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def on_invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = "；".join(_explain(entry) for entry in exc.errors()) or "请求的内容不对"
        return error_response(request, "VALIDATION_ERROR", detail, 422)

    @app.exception_handler(Exception)
    async def on_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.error("没有处理的异常 | %s", _where(request), exc_info=exc)
        return error_response(request, "INTERNAL_ERROR", INTERNAL_DETAIL, 500)
