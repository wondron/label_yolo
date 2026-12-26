"""每个请求都要过的两道：给一个追踪号；拒绝不是从本机页面发来的请求。"""

from __future__ import annotations

import re
import uuid
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TRACE_HEADER = "X-Trace-Id"
# 客户端给的追踪号会进响应头和日志：只收短的、无害的
_TRACE_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")


def trace_id_of(request: Request) -> str:
    return getattr(request.state, "trace_id", "") or "-"


class TraceIdMiddleware:
    """请求头 X-Trace-Id 有效就用它，否则生成一个；日志、错误响应和响应头里都是同一个。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = Headers(scope=scope).get(TRACE_HEADER, "")
        trace_id = given if _TRACE_ID.fullmatch(given) else uuid.uuid4().hex[:16]
        scope.setdefault("state", {})["trace_id"] = trace_id

        async def send_with_trace_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[TRACE_HEADER] = trace_id
            await send(message)

        await self.app(scope, receive, send_with_trace_id)


class LocalOnlyMiddleware:
    """服务没有登录，靠这里挡住别的网站。

    用户打开的任何网页都能让浏览器往 127.0.0.1 发请求：看 Origin 就知道请求是哪个页面发的；看 Host 能挡住把
    自己的域名解析到 127.0.0.1 的网站。
    """

    def __init__(self, app: ASGIApp, allowed_hosts: tuple[str, ...]) -> None:
        self.app = app
        self._allowed = frozenset(allowed_hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and "*" not in self._allowed:
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            allowed = self._knows(f"//{headers.get('host', '')}") and (origin is None or self._knows(origin))
            if not allowed:
                from app.core.exceptions import error_response  # 它要用到本模块

                response = error_response(
                    Request(scope), "FORBIDDEN",
                    "不接受从这个地址来的请求。要用别的地址打开，请在 config.yaml 的 allowed_hosts 里加上它", 403,
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def _knows(self, address: str) -> bool:
        try:
            return (urlsplit(address).hostname or "") in self._allowed
        except ValueError:  # 不成样子的地址
            return False
