from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import router
from app.bootstrap.lifespan import create_lifespan
from app.core.constants import SERVICE_NAME, VERSION
from app.core.exceptions import register_exception_handlers
from app.core.middleware import LocalOnlyMiddleware, TraceIdMiddleware
from app.core.settings import Settings


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title=SERVICE_NAME, version=VERSION, lifespan=create_lifespan(settings))
    # 后加的包在外面：先有追踪号，被挡掉的请求也能在日志里对上
    app.add_middleware(LocalOnlyMiddleware, allowed_hosts=settings.server.allowed_hosts)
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
