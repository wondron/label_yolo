"""定下来以后基本不变的值。随机器变化的在 config/config.yaml，见 app.core.settings。"""

from __future__ import annotations

from pathlib import Path

SERVICE_NAME = "label-yolo"
VERSION = "0.1.0"

# backend/ 目录：配置里的相对路径都从这里算，和从哪个目录启动无关
BACKEND_DIR = Path(__file__).resolve().parents[2]
CONFIG_FILE = BACKEND_DIR / "config" / "config.yaml"
OUTPUT_DIR = BACKEND_DIR / "output"
# 前端构建好以后由后端一起提供，只开一个进程就能用
FRONTEND_DIST = BACKEND_DIR.parent / "frontend" / "dist"

# 接口和配置共用的允许范围
INTERVAL_MIN_SECONDS = 0.01
INTERVAL_MAX_SECONDS = 3600.0
CONFIDENCE_MIN = 0.01
CONFIDENCE_MAX = 0.99

CLASS_NAME_MAX = 64
PROJECT_NAME_MAX = 60
BATCH_NAME_MAX = 120

# 列表缩略图的长边（像素）和 JPEG 质量
THUMB_LONG_SIDE = 320
THUMB_JPEG_QUALITY = 80

# 上传的图片扩展名 -> 存下来的扩展名。这几种浏览器能显示，YOLO 训练也认
IMAGE_SUFFIXES = {".jpg": ".jpg", ".jpeg": ".jpg", ".png": ".png", ".bmp": ".bmp", ".webp": ".webp"}
