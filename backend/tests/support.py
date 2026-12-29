"""测试共用的东西：真的应用、临时的数据目录、现场生成的小图片、小视频和小模型。"""

from __future__ import annotations

import dataclasses
import io
import logging
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.bootstrap.application import create_app
from app.core.settings import ImportSettings, LoggingSettings, ModelSettings, ServerSettings, Settings, StorageSettings

logging.disable(logging.CRITICAL)  # 这里很多失败是故意的


def picture(seed: int = 0, *, width: int = 64, height: int = 48, suffix: str = ".png") -> bytes:
    """每个 seed 一张不同的小图。"""
    pixels = np.random.default_rng(seed).integers(0, 255, (height, width, 3), np.uint8)
    return cv2.imencode(suffix, pixels)[1].tobytes()


def photo(orientation: int, *, width: int = 60, height: int = 40) -> bytes:
    """带旋转标记的照片：左上角一块是红的，其余是蓝的。"""
    image = Image.new("RGB", (width, height), (0, 0, 255))
    image.paste((255, 0, 0), (0, 0, width // 2, height // 2))
    exif = Image.Exif()
    exif[0x0112] = orientation
    output = io.BytesIO()
    image.save(output, "JPEG", quality=95, exif=exif)
    return output.getvalue()


def video(path: Path, *, frames: int = 50, fps: float = 10.0, seed: int = 0) -> bytes:
    writer = cv2.VideoWriter(str(path), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 180))
    assert writer.isOpened()
    for index in range(frames):
        image = np.full((180, 320, 3), 30 + seed, np.uint8)
        cv2.rectangle(image, (index * 5 % 280, 60), (index * 5 % 280 + 40, 100), (0, 200, 255), -1)
        writer.write(image)
    writer.release()
    return path.read_bytes()


def box(class_id: int = 0, x1: float = 0.1, y1: float = 0.2, x2: float = 0.5, y2: float = 0.6, **more) -> dict:
    return {"class_id": class_id, "x1": x1, "y1": y1, "x2": x2, "y2": y2, **more}


class AppCase(unittest.TestCase):
    """self.client 连着一个真的应用；self.project 是新建好的项目，有「人」「人头」两个类别。"""

    imports = ImportSettings()
    server = ServerSettings()
    roots: tuple[str, ...] | None = None  # 能用临时目录里的哪些文件夹；None 是不限

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="标注 test ", ignore_cleanup_errors=True)  # 故意有中文和空格
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name)
        self.client = self.start()
        self.project = self.create("行人 检测", ["人", "人头"])
        self.url = f"/api/projects/{self.project['id']}"
        self.root = Path(self.project["path"])

    def start(self) -> TestClient:
        settings = Settings(
            server=dataclasses.replace(self.server, frontend_dist=self.temp / "没有前端"),
            storage=StorageSettings(
                data_dir=self.temp / "数据",
                allowed_roots=None if self.roots is None else tuple(self.temp / root for root in self.roots),
            ),
            imports=self.imports,
            model=ModelSettings(use_gpu=False),
            logging=LoggingSettings(save_to_file=False),
        )
        client = TestClient(create_app(settings), base_url="http://localhost")
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client

    # -- 常用的几步 ----------------------------------------------------------------------------

    def ok(self, response, status: int = 200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json() if response.content else None

    def fails(self, response, status: int, code: str) -> str:
        self.assertEqual(response.status_code, status, response.text)
        body = response.json()
        self.assertEqual((body["ok"], body["error"]), (False, code), body)
        self.assertEqual(body["trace_id"], response.headers["X-Trace-Id"])
        return body["detail"]

    def create(self, name: str, classes: list[str] = (), **more) -> dict:
        return self.ok(self.client.post("/api/projects", json={"name": name, "classes": list(classes), **more}), 201)

    def batch(self, name: str = "照片") -> str:
        return self.ok(self.client.post(f"{self.url}/batches", json={"name": name}), 201)["key"]

    def upload(self, key: str, name: str, data: bytes):
        return self.client.post(f"{self.url}/batches/{key}/images", params={"name": name}, content=data)

    def add_images(self, count: int, *, name: str = "照片", first_seed: int = 0) -> tuple[str, list[str]]:
        key = self.batch(name)
        names = [
            self.ok(self.upload(key, f"img{index}.png", picture(first_seed + index)), 201)["name"] for index in range(count)
        ]
        return key, names

    def images(self, **params) -> list[dict]:
        return self.ok(self.client.get(f"{self.url}/images", params=params))["images"]

    def annotation(self, key: str, name: str) -> dict:
        return self.ok(self.client.get(f"{self.url}/images/{key}/{name}/annotation"))

    def save(self, key: str, name: str, boxes: list[dict], status: str = "done", version: str | None = None):
        version = version or self.annotation(key, name)["version"]
        body = {"version": version, "status": status, "boxes": boxes}
        return self.client.put(f"{self.url}/images/{key}/{name}/annotation", json=body)

    def wait(self, job: dict, timeout: float = 30.0) -> dict:
        """等任务结束，返回最后的样子。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            jobs = self.ok(self.client.get(f"{self.url}/jobs"))["jobs"]
            current = next(item for item in jobs if item["id"] == job["id"])
            if current["status"] not in ("queued", "running"):
                return current
            time.sleep(0.02)
        self.fail(f"任务 {job['title']} 在 {timeout} 秒内没有结束")

    def finish(self, job: dict, timeout: float = 30.0) -> str:
        """等任务做完，返回它的结果说明。"""
        ended = self.wait(job, timeout)
        self.assertEqual(ended["status"], "finished", ended)
        return ended["result"]
