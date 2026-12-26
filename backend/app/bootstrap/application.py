from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import router
from app.bootstrap.lifespan import create_lifespan
from app.core.constants import SERVICE_NAME, VERSION
from app.core.exceptions import register_exception_handlers
from app.core.middleware import GuardMiddleware, TraceIdMiddleware
from app.core.session import SessionKeeper
from app.core.settings import Settings


def create_app(settings: Settings) -> FastAPI:
    sessions = SessionKeeper(settings.server.password)
    app = FastAPI(title=SERVICE_NAME, version=VERSION, lifespan=create_lifespan(settings, sessions))
    # 后加的包在外面：先有追踪号，被挡掉的请求也能在日志里对上
    app.add_middleware(GuardMiddleware, sessions=sessions, local_only=settings.server.local_only)
    app.add_middleware(TraceIdMiddleware)
    register_exception_handlers(app)
    app.include_router(router)
    if settings.server.frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=settings.server.frontend_dist, html=True), name="frontend")
    else:

        @app.get("/", include_in_schema=False)
        async def no_frontend() -> RedirectResponse:
            return RedirectResponse("/docs")

    return app
