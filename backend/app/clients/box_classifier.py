"""框分类器的模型：看框里的样子，判断它是两个类别里的哪一个。只用 OpenCV，不需要训练用的那些包。

模型是一个 ONNX 文件，由 app.clients.box_trainer 训练出来：

    输入 image         1 x 3 x 64 x 64，float32，0～255 的 BGR；减均值、除标准差都在模型里面
    输出 probability   1 x 2，是「原来的类别」和「挑出来的类别」的把握，加起来是 1

别的程序也能用这个文件，怎么取小图、怎么算把握写在 README 里，要和这里一步不差。
"""

from __future__ import annotations

import math
from collections.abc import Iterable

import cv2
import numpy as np

CROP_SIZE = 64  # 小图的边长
CROP_SCALE = 1.25  # 剪下来的正方形，边长是框长边的几倍：框周围的样子也有用


def _half_up(value: float) -> int:
    """四舍五入，正好一半时往上。不用 round：它往偶数靠，别的语言里不是这样。"""
    return math.floor(value + 0.5)


def cut(image: np.ndarray, corners: tuple[float, float, float, float], *, scale: float, size: int) -> np.ndarray:
    """框 -> 模型要的小图（BGR，size x size）。corners：左上角和右下角，像素，可以是小数。

    以框的中心为中心剪一块正方形，超出图片的部分用边缘的像素补，再缩放。
    """
    x1, y1, x2, y2 = corners
    side = max(x2 - x1, y2 - y1) * scale
    left, top = _half_up((x1 + x2) / 2 - side / 2), _half_up((y1 + y2) / 2 - side / 2)
    edge = max(_half_up(side), 1)
    right, bottom = left + edge, top + edge
    height, width = image.shape[:2]
    square = cv2.copyMakeBorder(
        image[max(top, 0) : bottom, max(left, 0) : right],
        max(-top, 0), max(bottom - height, 0), max(-left, 0), max(right - width, 0), cv2.BORDER_REPLICATE,
    )
    return cv2.resize(square, (size, size), interpolation=cv2.INTER_AREA if edge > size else cv2.INTER_LINEAR)


class BoxModel:
    """加载好的模型。不能几个线程同时用。"""

    def __init__(self, data: bytes) -> None:
        try:
            self._net = cv2.dnn.readNetFromONNX(np.frombuffer(data, np.uint8))
        except cv2.error as exc:
            raise ValueError("不是 OpenCV 能读的 ONNX 模型") from exc

    def certainties(self, crops: Iterable[np.ndarray]) -> list[float]:
        """每张小图是「挑出来的类别」的把握，0～1。"""
        found = []
        for crop in crops:
            self._net.setInput(cv2.dnn.blobFromImage(crop, 1.0, swapRB=False))  # 还是 0～255 的 BGR，只是换个排法
            found.append(float(self._net.forward()[0, 1]))
        return found
