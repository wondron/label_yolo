from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler

from app.core.settings import LoggingSettings

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)-10s | %(message)s"


def setup_logging(settings: LoggingSettings) -> None:
    """控制台加每天一个的日志文件（留 15 天）；uvicorn 的日志也走这里。"""
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if settings.save_to_file:
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            TimedRotatingFileHandler(settings.log_dir / "app.log", when="midnight", backupCount=15, encoding="utf-8")
        )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for old in root.handlers[:]:
        root.removeHandler(old)
        old.close()
    for handler in handlers:
        handler.setFormatter(logging.Formatter(_FORMAT, datefmt="%m-%d %H:%M:%S"))
        root.addHandler(handler)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)  # 每张缩略图一行，太吵
