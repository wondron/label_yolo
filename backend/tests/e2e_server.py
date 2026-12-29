"""给浏览器测试用的后端：和部署在服务器上一样要密码、只开放一个文件夹，数据全在临时目录，退出就删。

python -m tests.e2e_server <端口> <放测试模型和视频的文件夹>
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import uvicorn

from app.bootstrap.application import create_app
from app.core.settings import LoggingSettings, ModelSettings, ServerSettings, Settings, StorageSettings
from tests.onnx_models import save_colour_model
from tests.support import picture, video

PASSWORD = "e2e-password"


def make_dataset(root: Path) -> None:
    """服务器上「已经有的」一个小数据集：3 张图，都带标注，最后一张标的是另一个类别。"""
    for index in range(3):
        for kind in ("images", "labels"):
            (root / kind / "train").mkdir(parents=True, exist_ok=True)
        (root / "images" / "train" / f"old{index}.png").write_bytes(picture(900 + index, width=320, height=240))
        (root / "labels" / "train" / f"old{index}.txt").write_text(f"{index // 2} 0.5 0.5 0.4 0.4\n", "utf-8")
    (root / "classes.txt").write_text("human\nhat\n", "utf-8")


if __name__ == "__main__":
    port, files = int(sys.argv[1]), Path(sys.argv[2])
    files.mkdir(parents=True, exist_ok=True)
    save_colour_model(files / "colours.onnx", names={0: "human", 1: "green", 2: "blue"})  # 红色的图里有「human」
    video(files / "clip.mp4")  # 5 秒，每秒抽一张是 5 张
    with tempfile.TemporaryDirectory(prefix="label-yolo-e2e-", ignore_cleanup_errors=True) as directory:
        temp = Path(directory)
        make_dataset(temp / "shared" / "old-dataset")
        settings = Settings(
            server=ServerSettings(host="0.0.0.0", port=port, password=PASSWORD),
            storage=StorageSettings(data_dir=temp / "data", allowed_roots=(temp / "shared",)),
            model=ModelSettings(use_gpu=False),
            logging=LoggingSettings(save_to_file=False),
        )
        uvicorn.run(create_app(settings), host="127.0.0.1", port=port, log_level="warning")
