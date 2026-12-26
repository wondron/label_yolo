"""每个请求都要过的两道：给一个追踪号；看这个请求该不该理。"""

from __future__ import annotations

import re
import uuid
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.session import COOKIE_NAME, SessionKeeper

TRACE_HEADER = "X-Trace-Id"
# 客户端给的追踪号会进响应头和日志：只收短的、无害的
_TRACE_ID = re.compile(r"[A-Za-z0-9._:-]{1,64}")

_LOCAL_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
# 没登录也能用的：问要不要登录、登录本身、监控看服务活没活着
_OPEN_PATHS = frozenset({"/api/session", "/api/login", "/api/health"})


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


class GuardMiddleware:
    """不该理的请求：

    - 别的网站的页面发来的。用户打开的任何网页都能让浏览器往这里发请求，看 Origin 是不是自己的页面就知道。
    - 设了密码、但还没登录的。
    - 没设密码、只给本机用时，用别的名字找来的：有的网站会把自己的域名解析到 127.0.0.1。
    """

    def __init__(self, app: ASGIApp, *, sessions: SessionKeeper, local_only: bool) -> None:
        self.app = app
        self._sessions = sessions
        self._check_host = local_only and not sessions.required

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refused = self._refuse(Request(scope)) if scope["type"] == "http" else None
        if refused is None:
            await self.app(scope, receive, send)
            return
        from app.core.exceptions import error_response  # 它要用到本模块

        await error_response(Request(scope), *refused)(scope, receive, send)

    def _refuse(self, request: Request) -> tuple[str, str, int] | None:
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if origin is not None and _split(origin)[1] != host.lower():
            return "FORBIDDEN", "不接受别的网站发来的请求。如果前面有 nginx，要让它把 Host 原样传过来", 403
        if self._check_host and _split(f"//{host}")[0] not in _LOCAL_NAMES:
            return "FORBIDDEN", "现在只能在这台机器上用 localhost 打开。要给别的机器用，请看 README 的「部署到服务器」", 403
        path = request.url.path
        if path.startswith("/api/") and path not in _OPEN_PATHS and not self._sessions.valid(request.cookies.get(COOKIE_NAME)):
            return "LOGIN_REQUIRED", "请先登录", 401
        return None


def _split(address: str) -> tuple[str, str]:
    """(主机名, 主机名和端口)；不成样子的地址是两个空字符串。"""
    try:
        parts = urlsplit(address)
        return parts.hostname or "", parts.netloc.lower()
    except ValueError:
        return "", ""
