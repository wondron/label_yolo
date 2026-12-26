from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app.bootstrap.state import build_state
from app.core.logging import setup_logging
from app.core.session import SessionKeeper
from app.core.settings import Settings

logger = logging.getLogger("lifespan")


def create_lifespan(settings: Settings, sessions: SessionKeeper):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging(settings.logging)
        state = build_state(settings, sessions)
        state.projects.load()
        state.jobs.start()
        app.state.runtime = state
        logger.info("后端已启动：%s:%d，%s，数据放在 %s", settings.server.host, settings.server.port,
                    "要登录" if sessions.required else "不用登录", settings.storage.data_dir)
        if not settings.server.local_only and not sessions.required:
            logger.warning("别的机器也能连上，但没有设密码：能连上的人都能改、能删全部数据")
        try:
            yield
        finally:
            await run_in_threadpool(state.jobs.stop)  # 做完手上这一份就停，剩下的重新开始时接着做
            await run_in_threadpool(state.auto_label.close)
            logger.info("后端已停止")

    return lifespan
