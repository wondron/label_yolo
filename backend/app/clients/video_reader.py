"""用 OpenCV（自带的 FFmpeg）解码视频。

一帧一帧按顺序读，从不跳着读：很多文件跳转并不准，而同一个视频每次导入，第几帧必须是同一个画面。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Container, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from app.core.errors import AppError


@dataclass(frozen=True, slots=True)
class VideoInfo:
    width: int
    height: int
    fps: float  # 文件里没写就是 0
    duration_seconds: float  # 同上


@dataclass(frozen=True, slots=True)
class Sample:
    """该抽的一帧。已经有这一帧时 image 是 None。"""

    index: int
    image: np.ndarray | None


@contextmanager
def _capture(path: Path) -> Iterator[cv2.VideoCapture]:
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    try:
        if not capture.isOpened():
            raise AppError("VIDEO_UNREADABLE", "打不开这个视频：文件不完整，或者编码格式不支持")
        yield capture
    finally:
        capture.release()  # 不放开的话 Windows 删不掉这个文件


def _positive(value: float) -> float:
    return value if math.isfinite(value) and value > 0 else 0.0


def _fps(capture: cv2.VideoCapture) -> float:
    fps = _positive(capture.get(cv2.CAP_PROP_FPS))
    return fps if fps <= 1000 else 0.0  # 有的流报的是时间基（90000），不是帧率


def probe_video(path: Path) -> VideoInfo:
    """解出第一帧：证明能解码，也得到真实（转正以后）的尺寸。"""
    with _capture(path) as capture:
        ok, image = capture.read()
        if not ok or image is None or not image.size:
            raise AppError("VIDEO_UNREADABLE", "解不出这个视频的画面：文件不完整，或者编码格式不支持")
        fps = _fps(capture)
        frames = _positive(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        height, width = image.shape[:2]
    return VideoInfo(width, height, fps, frames / fps if fps else 0.0)


class SampleReader:
    """每隔 interval_seconds 取一帧。

    间隔缩小成几分之一时，原来取的帧还在，只是中间多了几帧：所以同一个视频可以再上传一次来抽得更密。
    """

    def __init__(self, path: Path, interval_seconds: float) -> None:
        self._path = path
        self._interval = interval_seconds
        self._start = 0.0  # 第一帧的时间戳，有的文件不是从 0 开始
        self.position = 0.0  # 读到第几秒了

    def read(self, have: Container[int], check: Callable[[], None]) -> Iterator[Sample]:
        """have：已经有了、不用再给图像的帧号。check：每读一帧调一次，要停的时候由它抛异常。"""
        with _capture(self._path) as capture:
            fps = _fps(capture) or 25.0
            index = -1
            due = 0  # 下一帧该在第几个间隔
            while True:
                check()
                if not capture.grab():  # 读完了，或者从这里开始坏了
                    return
                index += 1
                self.position = self._seconds(capture, index, fps)
                if self.position + 1e-6 < due * self._interval:
                    continue
                due = math.floor((self.position + 1e-6) / self._interval) + 1
                if index in have:
                    yield Sample(index, None)
                    continue
                ok, image = capture.retrieve()
                if ok and image is not None and image.size:
                    yield Sample(index, image)

    def _seconds(self, capture: cv2.VideoCapture, index: int, fps: float) -> float:
        """用文件里的时间戳，帧率不固定的视频也准；没有就按帧率算。"""
        seconds = capture.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if index == 0:
            self._start = seconds if math.isfinite(seconds) else 0.0
            return 0.0
        seconds -= self._start
        return seconds if math.isfinite(seconds) and seconds > self.position else index / fps
