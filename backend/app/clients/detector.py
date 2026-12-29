"""用 ONNX 格式的 YOLO 检测模型找目标，由 ONNX Runtime 运行，不需要 ultralytics。

认 ultralytics 导出的检测模型（YOLOv8、YOLO11、YOLO26 等）。输出有两种，看导出时有没有把去重（NMS）做进模型：

    (1, 4 + 类别数, N)   中心x 中心y 宽 高，然后每个类别一个分数；同一个目标会有很多框
    (1, N, 6)            x1 y1 x2 y2 分数 类别，已经去过重

坐标都是模型输入里的像素；图片等比缩放后居中放进去，四周补灰。
"""

from __future__ import annotations

import ast
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.core.errors import AppError

logger = logging.getLogger("detector")

EXPORT_COMMAND = "yolo export model=best.pt format=onnx"

# 同一类的两个框重叠（IoU）超过这个值，算同一个目标
_SAME_OBJECT = 0.5
_MAX_DETECTIONS = 300
_MIN_SIDE_PIXELS = 3  # 页面上人也画不出更小的框
_BORDER_GREY = 114  # YOLO 训练时图片四周补的就是这个灰
_DEFAULT_SIZE = (640, 640)
_INPUT_TYPES = {"tensor(float)": np.float32, "tensor(float16)": np.float16}


@dataclass(frozen=True, slots=True)
class Detection:
    """两个角，占图片宽高的比例。"""

    class_id: int
    confidence: float
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True, slots=True)
class _Placement:
    """图片在模型输入里的位置，单位是输入的像素。"""

    left: int
    top: int
    width: int
    height: int


def _fit(image: np.ndarray, size: tuple[int, int]) -> tuple[np.ndarray, _Placement]:
    """等比缩放到刚好放进 (高, 宽)，居中，其余补灰。"""
    height, width = size
    scale = min(width / image.shape[1], height / image.shape[0])
    inner_width, inner_height = max(1, round(image.shape[1] * scale)), max(1, round(image.shape[0] * scale))
    at = _Placement((width - inner_width) // 2, (height - inner_height) // 2, inner_width, inner_height)
    canvas = np.full((height, width, 3), _BORDER_GREY, np.uint8)
    canvas[at.top : at.top + inner_height, at.left : at.left + inner_width] = cv2.resize(
        image, (inner_width, inner_height), interpolation=cv2.INTER_LINEAR
    )
    return canvas, at


def _read_output(output: np.ndarray, class_count: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """一张图的输出里每个框的 (两个角, 分数, 类别)。"""
    if output.ndim == 2 and output.shape[0] == 4 + class_count:
        centre, side = output[:2].T, output[2:4].T
        scores = output[4:]
        return np.hstack((centre - side / 2, centre + side / 2)), scores.max(axis=0), scores.argmax(axis=0)
    if output.ndim == 2 and output.shape[1] == 6:
        return output[:, :4], output[:, 4], output[:, 5].astype(int)
    raise AppError("MODEL_INVALID", f"看不懂这个模型的输出（形状 {output.shape}），请用 ultralytics 重新导出：{EXPORT_COMMAND}")


def _select(
    corners: np.ndarray, scores: np.ndarray, found: np.ndarray, *,
    at: _Placement, image_size: tuple[int, int], confidence: float, classes: Mapping[int, int],
) -> list[Detection]:
    """值得给人看的框，把握大的在前。image_size：原图的 (宽, 高)。"""
    sure = scores >= confidence
    corners, scores = corners[sure].astype(float), scores[sure].astype(float)
    class_ids = np.array([classes.get(int(class_id), -1) for class_id in found[sure]], dtype=int)
    corners = ((corners - (at.left, at.top, at.left, at.top)) / (at.width, at.height, at.width, at.height)).clip(0, 1)
    large = ((corners[:, 2:] - corners[:, :2]) * image_size >= _MIN_SIDE_PIXELS).all(axis=1)
    keep = large & (class_ids >= 0)
    corners, scores, class_ids = corners[keep], scores[keep], class_ids[keep]
    # 已经去过重的模型也再去一遍：模型的几个类别可能对到项目的同一个类别，同一个目标就有了两个框
    return [
        Detection(int(class_ids[index]), float(scores[index]), *map(float, corners[index]))
        for index in _strongest(corners, scores, class_ids)[:_MAX_DETECTIONS]
    ]


def _strongest(corners: np.ndarray, scores: np.ndarray, class_ids: np.ndarray) -> list[int]:
    """同一类里重叠太多的只留把握最大的。返回留下的是第几个，把握大的在前。"""
    rectangles = np.hstack((corners[:, :2], corners[:, 2:] - corners[:, :2]))
    return [int(index) for index in cv2.dnn.NMSBoxesBatched(rectangles, scores, class_ids, 0.0, _SAME_OBJECT)]


def strongest(found: Sequence[Detection]) -> list[int]:
    """改过类别以后再去一次重，规则和找目标时一样。返回留下的是第几个，把握大的在前。"""
    if not found:
        return []
    return _strongest(
        np.array([(box.x1, box.y1, box.x2, box.y2) for box in found]),
        np.array([box.confidence for box in found]), np.array([box.class_id for box in found]),
    )


def _runtime() -> Any:
    """用到时才导入：没装它，标注和导出照常能用。"""
    try:
        import onnxruntime
    except ImportError as exc:
        raise AppError(
            "MODEL_RUNTIME_MISSING",
            "后端环境里没有 onnxruntime。运行 pip install onnxruntime（有 NVIDIA 显卡就装 onnxruntime-gpu[cuda,cudnn]），再重启后端",
        ) from exc
    return onnxruntime


def _open(path: Path, providers: list[Any], *, optimize: bool) -> Any:
    runtime = _runtime()
    options = runtime.SessionOptions()
    if not optimize:
        options.graph_optimization_level = runtime.GraphOptimizationLevel.ORT_DISABLE_ALL
    try:
        return runtime.InferenceSession(str(path), options, providers=providers)
    except Exception as exc:  # onnxruntime 每种原因都有自己的异常类型
        logger.warning("加载不了模型 %s", path, exc_info=exc)
        raise AppError("MODEL_INVALID", f"加载不了模型 {path.name}：文件损坏，或者不是 ONNX 模型") from exc


def _class_names(session: Any) -> dict[int, str]:
    metadata = session.get_modelmeta().custom_metadata_map
    task = metadata.get("task", "detect")
    if task != "detect":
        raise AppError("MODEL_INVALID", f"这是 {task} 模型，自动标注要用目标检测（detect）模型")
    try:
        names = ast.literal_eval(metadata["names"])
        return {int(class_id): str(name) for class_id, name in names.items()}
    except (KeyError, ValueError, SyntaxError, AttributeError) as exc:
        raise AppError("MODEL_INVALID", f"这个 ONNX 文件里没有类别名，请用 ultralytics 重新导出：{EXPORT_COMMAND}") from exc


def read_class_names(path: Path) -> list[str]:
    """模型认识的类别。只读文件里的说明，所以用 CPU 打开、不做优化。"""
    return list(_class_names(_open(path, ["CPUExecutionProvider"], optimize=False)).values())


class OnnxDetector:
    """加载好的模型。不能几个线程同时用；对象没了，占的显存也就还了。"""

    def __init__(self, path: Path, *, use_gpu: bool, device_id: int) -> None:
        providers: list[Any] = ["CPUExecutionProvider"]
        if use_gpu and "CUDAExecutionProvider" in _runtime().get_available_providers():
            if hasattr(_runtime(), "preload_dlls"):  # 1.21 起：pip 装的 CUDA 库不在系统找库的路径里，要先加载
                _runtime().preload_dlls()
            providers.insert(0, ("CUDAExecutionProvider", {"device_id": device_id}))  # 启动不了时它自己改用 CPU
        self._session = _open(path, providers, optimize=True)
        self.names = _class_names(self._session)
        self.device = "GPU" if self._session.get_providers()[0] == "CUDAExecutionProvider" else "CPU"
        self._input, self._type, self._size = self._read_input()
        logger.info("加载了模型 %s：用 %s，%d 个类别，输入 %d×%d", path.name, self.device, len(self.names), *self._size[::-1])

    def _read_input(self) -> tuple[str, type, tuple[int, int]]:
        """输入的名字、数值类型和 (高, 宽)。"""
        inputs = self._session.get_inputs()
        if len(inputs) != 1 or len(inputs[0].shape) != 4 or inputs[0].type not in _INPUT_TYPES:
            raise AppError("MODEL_INVALID", f"这个模型的输入不是一张图片，请用 ultralytics 重新导出：{EXPORT_COMMAND}")
        batch, channels, *size = inputs[0].shape  # 不固定的维度是名字或 None，不是数字
        if (isinstance(batch, int) and batch != 1) or (isinstance(channels, int) and channels != 3):
            raise AppError("MODEL_INVALID", "这个模型一次要好几张图，或者输入不是彩色图，请用 batch=1 重新导出")
        if not all(isinstance(side, int) and side > 0 for side in size):
            size = self._trained_size()
        return inputs[0].name, _INPUT_TYPES[inputs[0].type], (size[0], size[1])

    def _trained_size(self) -> tuple[int, int]:
        """输入大小不固定的模型，用文件里写的训练尺寸。"""
        try:
            height, width = ast.literal_eval(self._session.get_modelmeta().custom_metadata_map["imgsz"])
            return int(height), int(width)
        except (KeyError, ValueError, SyntaxError, TypeError):
            return _DEFAULT_SIZE

    def detect(self, image: np.ndarray, confidence: float, classes: Mapping[int, int]) -> list[Detection]:
        """image：BGR。classes：模型的类别编号 -> 项目的类别编号，不在里面的不要。"""
        canvas, at = _fit(image, self._size)
        tensor = cv2.dnn.blobFromImage(canvas, 1 / 255, swapRB=True).astype(self._type)
        try:
            output = self._session.run(None, {self._input: tensor})[0][0]
        except Exception as exc:
            logger.exception("模型在 %s 上跑不起来", self.device)
            hint = "，可能是显存不够：关掉别的占显卡的程序，或者把 config.yaml 里的 use_gpu 改成 false" if self.device == "GPU" else ""
            raise AppError("MODEL_INVALID", f"模型运行失败{hint}") from exc
        return _select(
            *_read_output(output.astype(np.float32, copy=False), len(self.names)),
            at=at, image_size=(image.shape[1], image.shape[0]), confidence=confidence, classes=classes,
        )
