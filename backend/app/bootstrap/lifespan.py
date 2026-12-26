from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app.bootstrap.state import build_state
from app.core.logging import setup_logging
from app.core.settings import Settings

logger = logging.getLogger("lifespan")


def create_lifespan(settings: Settings):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging(settings.logging)
        state = build_state(settings)
        state.projects.load()
        state.jobs.start()
        app.state.runtime = state
        logger.info("后端已启动：http://%s:%d，项目默认放在 %s", settings.server.host, settings.server.port,
                    settings.storage.data_dir)
        try:
            yield
        finally:
            await run_in_threadpool(state.jobs.stop)  # 做完手上这一份就停，剩下的重新开始时接着做
            await run_in_threadpool(state.auto_label.close)
            logger.info("后端已停止")

    return lifespan
