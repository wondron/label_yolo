"""现场生成的小 ONNX 模型：检测用的和 ultralytics 导出的一样，分类用的和这里训练出来的一样。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from onnx import TensorProto, helper, numpy_helper, save_model

SIZE = 64  # 模型的输入是 64 x 64


def save_colour_model(
    path: Path, *, names: dict[int, str] | None = None, end_to_end: bool = False, metadata: dict[str, str] | None = None
) -> Path:
    """每个颜色通道一个占满整张图的框：类别 0、1、2 的分数是 R、G、B 的平均值。

    end_to_end：输出 (1, N, 6)，否则输出 (1, 4 + 类别数, N)。
    """
    names = names or {0: "red", 1: "green", 2: "blue"}

    def constant(name: str, values) -> object:
        return numpy_helper.from_array(np.array(values, dtype=np.float32), name)

    nodes = [
        helper.make_node("ReduceMean", ["images"], ["means"], axes=[2, 3], keepdims=0),
        helper.make_node("Unsqueeze", ["means", "axis"], ["column"]),
    ]
    if end_to_end:
        full = (0.0, 0.0, float(SIZE), float(SIZE))
        constants = [constant("boxes", np.tile(np.array(full), (1, 3, 1))), constant("classes", [[[0], [1], [2]]])]
        nodes.append(helper.make_node("Concat", ["boxes", "column", "classes"], ["output0"], axis=2))
        shape = [1, 3, 6]
    else:
        centre = np.array([SIZE / 2, SIZE / 2, SIZE, SIZE])[None, :, None]
        constants = [constant("boxes", np.tile(centre, (1, 1, 3))), constant("identity", np.eye(3)[None])]
        nodes += [
            helper.make_node("Mul", ["column", "identity"], ["scores"]),
            helper.make_node("Concat", ["boxes", "scores"], ["output0"], axis=1),
        ]
        shape = [1, 7, 3]
    graph = helper.make_graph(
        nodes, "colours",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, SIZE, SIZE])],
        [helper.make_tensor_value_info("output0", TensorProto.FLOAT, shape)],
        [*constants, numpy_helper.from_array(np.array([2], dtype=np.int64), "axis")],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)], ir_version=8)
    values = {"task": "detect", "names": repr(names), "imgsz": repr([SIZE, SIZE])} | (metadata or {})
    helper.set_model_props(model, {key: value for key, value in values.items() if value})
    save_model(model, str(path))
    return path


GRID = ((0.0625, 0.4375), (0.5625, 0.9375))  # 下面这个模型标出来的框，两条边在哪儿


def save_grid_model(path: Path, names: dict[int, str]) -> Path:
    """把图平均分成四格，每格中间一个框：哪个颜色最亮就是哪一类（红、绿、蓝是类别 0、1、2），有多亮就有多大把握，黑的没有。

    图要是正方形，不然四周要补灰，格子就对不上了。框的边在 GRID 里。
    """
    centres = [(SIZE * (0.25 + 0.5 * column), SIZE * (0.25 + 0.5 * row)) for row in range(2) for column in range(2)]
    side = SIZE * (GRID[0][1] - GRID[0][0])
    boxes = np.array([(x, y, side, side) for x, y in centres], np.float32).T[None]
    nodes = [
        helper.make_node("AveragePool", ["images"], ["means"], kernel_shape=[SIZE // 2] * 2, strides=[SIZE // 2] * 2),
        helper.make_node("Reshape", ["means", "shape"], ["scores"]),
        helper.make_node("Concat", ["boxes", "scores"], ["output0"], axis=1),
    ]
    graph = helper.make_graph(
        nodes, "grid",
        [helper.make_tensor_value_info("images", TensorProto.FLOAT, [1, 3, SIZE, SIZE])],
        [helper.make_tensor_value_info("output0", TensorProto.FLOAT, [1, 7, 4])],
        [numpy_helper.from_array(boxes, "boxes"), numpy_helper.from_array(np.array([1, 3, 4], np.int64), "shape")],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)], ir_version=8)
    helper.set_model_props(model, {"task": "detect", "names": repr(names), "imgsz": repr([SIZE, SIZE])})
    save_model(model, str(path))
    return path


def blue_classifier() -> bytes:
    """装作训练好的框分类器：小图越蓝，越有把握是「挑出来的类别」；平均的蓝是 128 时正好一半。"""
    weights = np.zeros((2, 3, 1, 1), np.float32)
    weights[1, 0] = 0.05  # 输入是 BGR，第 0 个通道是蓝
    nodes = [
        helper.make_node("Conv", ["image", "weights", "bias"], ["maps"], kernel_shape=[1, 1]),
        helper.make_node("GlobalAveragePool", ["maps"], ["means"]),
        helper.make_node("Flatten", ["means"], ["scores"], axis=1),
        helper.make_node("Softmax", ["scores"], ["probability"], axis=1),
    ]
    graph = helper.make_graph(
        nodes, "blue",
        [helper.make_tensor_value_info("image", TensorProto.FLOAT, [1, 3, SIZE, SIZE])],
        [helper.make_tensor_value_info("probability", TensorProto.FLOAT, [1, 2])],
        [numpy_helper.from_array(weights, "weights"), numpy_helper.from_array(np.array([0, -6.4], np.float32), "bias")],
    )
    return helper.make_model(graph, opset_imports=[helper.make_opsetid("", 12)], ir_version=7).SerializeToString()
