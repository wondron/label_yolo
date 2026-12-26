"""入口：python main.py"""

from __future__ import annotations

from app.bootstrap.application import create_app
from app.core.settings import load_settings

settings = load_settings()
app = create_app(settings)


if __name__ == "__main__":
    import uvicorn

    # 后台任务和文件锁都在这个进程里：只能跑一个进程，不要加 workers。
    # 停的时候最多等 5 秒：有人正在传几个 GB 的视频，也不能一直停不下来；断了的上传可以接着传
    uvicorn.run(app, host=settings.server.host, port=settings.server.port, timeout_graceful_shutdown=5)
