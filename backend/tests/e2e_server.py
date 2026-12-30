"""给浏览器测试用的后端：和部署在服务器上一样要密码、只开放一个文件夹。

python -m tests.e2e_server <端口> <放测试模型、视频和数据的文件夹>

数据在里面的 run-<端口> 里，退出就删。Playwright 收尾时是强行结束这个进程的，来不及删，
就留到下次开跑时先清掉：所以最多留一份。
"""

from __future__ import annotations

import contextlib
import shutil
import socket
import sys
from collections.abc import Iterator
from pathlib import Path

import uvicorn

from app.bootstrap.application import create_app
from app.core.settings import LoggingSettings, ModelSettings, ServerSettings, Settings, StorageSettings
from tests.onnx_models import save_colour_model
from tests.support import picture, video

PASSWORD = "e2e-password"
MARKER = ".label-yolo-e2e"  # 数据文件夹里的记号：有它才是这里建的，才能整个清掉


@contextlib.contextmanager
def data_folder(port: int, files: Path) -> Iterator[tuple[Path, socket.socket]]:
    """占住端口，清掉上次留下的，给出一个空的文件夹。用完先删文件夹，再放开端口。

    没人看着就整个删，所以拿不准就不启动：端口有人占着，里面可能是它正在用的数据；没有记号，就不是这里建的。
    """
    folder = files / f"run-{port}"
    marker = folder / MARKER
    try:
        # 不要换成自己设 SO_REUSEADDR：Windows 上设了它，别人正占着的端口也绑得上。create_server 只在别的系统上设
        listener = socket.create_server(("127.0.0.1", port))
    except OSError as error:
        sys.exit(
            f"没有启动：端口 {port} 占不到，多半是还有一个测试用的后端开着。{folder} 里可能是它正在用的数据，所以没有动。\n"
            f"先停掉占着端口的那个，或者设环境变量 E2E_PORT 换一个端口。系统说的原因：{error.strerror}"
        )
    # 给出去的是副本：uvicorn 停下来时会关掉它，而端口要占到数据删完，不然这中间起的第二个会被删掉数据
    with listener, listener.dup() as copy:
        folder.mkdir(parents=True, exist_ok=True)
        if not marker.is_file() and any(folder.iterdir()):
            sys.exit(
                f"没有启动：{folder} 里有东西，却没有记号文件 {MARKER}，不像是浏览器测试留下的，所以一个文件都没删。\n"
                "里面有要留的就挪到别处，没有就把这个文件夹删掉，再跑一次。"
            )
        try:
            _empty(folder)
        except OSError as error:
            sys.exit(
                f"没有启动：上次浏览器测试留下的 {folder} 清不干净（{error}）。\n"
                "带着它往下跑，两次测试的项目会混在一起。关掉正开着里面文件的程序，再跑一次；还不行就手工删掉这个文件夹。"
            )
        marker.write_text("浏览器测试自己建的，下次开跑时会整个清掉，要留的东西不要放在这里。\n", "utf-8")
        try:
            yield folder, copy
        finally:
            with contextlib.suppress(OSError):  # 删不掉就留着：记号还在，下次开跑再清
                _empty(folder)
                marker.unlink()
                folder.rmdir()


def _empty(folder: Path) -> None:
    """删掉里面的东西，留着记号：删到一半停下来，下次还认得出是这里建的。"""
    for path in folder.iterdir():
        if path.is_dir():
            shutil.rmtree(path)
        elif path.name != MARKER:
            path.unlink()


def make_dataset(root: Path) -> None:
    """服务器上「已经有的」一个小数据集：3 张图，都带标注，最后一张标的是另一个类别。"""
    for index in range(3):
        for kind in ("images", "labels"):
            (root / kind / "train").mkdir(parents=True, exist_ok=True)
        (root / "images" / "train" / f"old{index}.png").write_bytes(picture(900 + index, width=320, height=240))
        (root / "labels" / "train" / f"old{index}.txt").write_text(f"{index // 2} 0.5 0.5 0.4 0.4\n", "utf-8")
    (root / "classes.txt").write_text("human\nhat\n", "utf-8")


if __name__ == "__main__":
    port, files = int(sys.argv[1]), Path(sys.argv[2]).resolve()
    with data_folder(port, files) as (temp, listener):
        save_colour_model(files / "colours.onnx", names={0: "human", 1: "green", 2: "blue"})  # 红色的图里有「human」
        video(files / "clip.mp4")  # 5 秒，每秒抽一张是 5 张
        make_dataset(temp / "shared" / "old-dataset")
        settings = Settings(
            server=ServerSettings(host="0.0.0.0", port=port, password=PASSWORD),
            storage=StorageSettings(data_dir=temp / "data", allowed_roots=(temp / "shared",)),
            model=ModelSettings(use_gpu=False),
            logging=LoggingSettings(save_to_file=False),
        )
        server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="warning"))
        with contextlib.suppress(KeyboardInterrupt):
            server.run(sockets=[listener])
