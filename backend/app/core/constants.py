"""定下来以后基本不变的值。随机器变化的在 config/config.yaml，见 app.core.settings。"""

from __future__ import annotations

from pathlib import Path

SERVICE_NAME = "label-yolo"
VERSION = "0.1.0"

# backend/ 目录：配置里的相对路径都从这里算，和从哪个目录启动无关
BACKEND_DIR = Path(__file__).resolve().parents[2]
CONFIG_FILE = BACKEND_DIR / "config" / "config.yaml"
# 只属于这台机器的设置（端口、密码、数据放哪儿），盖过上面那份；不进 git
LOCAL_CONFIG_FILE = BACKEND_DIR / "config" / "config.local.yaml"
# 密码也可以用环境变量给，盖过配置文件：用 Docker 时不用把它写进文件
PASSWORD_VARIABLE = "LABEL_YOLO_PASSWORD"
OUTPUT_DIR = BACKEND_DIR / "output"
# 前端构建好以后由后端一起提供，只开一个进程就能用
FRONTEND_DIST = BACKEND_DIR.parent / "frontend" / "dist"

# 接口和配置共用的允许范围
INTERVAL_MIN_SECONDS = 0.01
INTERVAL_MAX_SECONDS = 3600.0
CONFIDENCE_MIN = 0.01
CONFIDENCE_MAX = 0.99

# 标注质检：标注的框和模型的框重叠（IoU）到多少才算对上了，页面上可以改；后面两个是允许的范围
CHECK_IOU = 0.5
CHECK_IOU_MIN = 0.1
CHECK_IOU_MAX = 0.9

# 分类器刚建好时的设置，每个分类器可以自己改：
# 最小边（像素），框的短边不到它就不拿来训练，自动标注时也不判；后面两个是允许的范围
CLASSIFIER_MIN_SIDE = 80
CLASSIFIER_MIN_SIDE_MIN = 8
CLASSIFIER_MIN_SIDE_MAX = 1024
# 阈值，有多大的把握才算挑出来的类别。最多几位小数：检验时每个框的把握也只存这么多位
CLASSIFIER_THRESHOLD = 0.5
CLASSIFIER_THRESHOLD_DIGITS = 4

CLASS_NAME_MAX = 64
PROJECT_NAME_MAX = 60
PASSWORD_MIN = 6
BATCH_NAME_MAX = 120
# 批次和图片的名字会成为文件路径的一部分：只许有字母（任何文字）、数字、_ 和 -，所以绝不会跑到项目外面去
KEY_PATTERN = r"^[\w-]{1,120}$"

# 列表缩略图的长边（像素）和 JPEG 质量
THUMB_LONG_SIDE = 320
THUMB_JPEG_QUALITY = 80

# 上传的图片扩展名 -> 存下来的扩展名。这几种浏览器能显示，YOLO 训练也认
IMAGE_SUFFIXES = {".jpg": ".jpg", ".jpeg": ".jpg", ".png": ".png", ".bmp": ".bmp", ".webp": ".webp"}
