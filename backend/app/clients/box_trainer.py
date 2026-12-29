"""训练框分类器的小卷积模型，导出成 ONNX。

要另外装 PyTorch 和 onnx，而且光导入就要好几秒：只有训练的任务才导入这个模块，没装它们别的功能都照常。
"""

from __future__ import annotations

import gc
import inspect
import io
import math
from collections.abc import Callable

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from app.clients.box_classifier import CROP_SIZE
from app.core.errors import AppError

EPOCHS = 40  # 把全部小图看几遍
_BATCH = 128
_SEED = 0  # 同样的小图，用 CPU 每次训练出来的就一样
_SHIFT = 6  # 随机平移最多几个像素


class _Net(nn.Module):
    """4 层「卷积 + BN + ReLU + 池化」，全局平均以后一个全连接，约 16.4 万个参数。输入是 0～255 的 BGR，归一化在里面。"""

    def __init__(self, mean: list[float], std: list[float]) -> None:
        super().__init__()
        self.register_buffer("mean", torch.tensor(mean, dtype=torch.float32).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor(std, dtype=torch.float32).view(1, 3, 1, 1))
        self.features = nn.Sequential(self._block(3, 24), self._block(24, 48), self._block(48, 96), self._block(96, 128))
        self.head = nn.Sequential(nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Dropout(0.3), nn.Linear(128, 2))

    @staticmethod
    def _block(before: int, after: int) -> nn.Module:
        return nn.Sequential(
            nn.Conv2d(before, after, 3, padding=1, bias=False), nn.BatchNorm2d(after), nn.ReLU(inplace=True), nn.MaxPool2d(2)
        )

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        return self.head(self.features((images - self.mean) / self.std))


class _WithCertainty(nn.Module):
    """导出时套一层 softmax：用的人拿到的直接是把握。"""

    def __init__(self, net: nn.Module) -> None:
        super().__init__()
        self.net = net

    def forward(self, images: torch.Tensor) -> torch.Tensor:
        return self.net(images).softmax(1)


def pick_device(*, use_gpu: bool, device_id: int) -> str:
    """能用显卡就用，返回 PyTorch 认的名字。"""
    usable = use_gpu and torch.cuda.is_available() and device_id < torch.cuda.device_count()
    return f"cuda:{device_id}" if usable else "cpu"


def train(
    crops: np.ndarray, picked: np.ndarray, *, flip: bool, device: str,
    check: Callable[[], None], on_epoch: Callable[[], None],
) -> bytes:
    """训练一个模型，返回 ONNX 文件的内容。crops、check 这些见 fit。"""
    try:
        return export(fit(crops, picked, flip=flip, device=device, check=check, on_epoch=on_epoch))
    except torch.cuda.OutOfMemoryError as exc:
        raise AppError(
            "TRAINER_UNAVAILABLE",
            "显存不够，训练不下去。请关掉别的占显卡的程序，或者把 config.yaml 里的 use_gpu 改成 false，用 CPU 训练",
        ) from exc


def _measure(images: torch.Tensor) -> tuple[list[float], list[float]]:
    """每个通道的均值和标准差。分批算：几万张小图一次全转成小数要占好几 GB。"""
    sums = torch.zeros(3, dtype=torch.float64, device=images.device)
    squares = torch.zeros(3, dtype=torch.float64, device=images.device)
    for part in images.split(4096):
        part = part.double()
        sums += part.sum((0, 2, 3))
        squares += (part * part).sum((0, 2, 3))
    count = images.numel() / 3
    mean = sums / count
    return mean.tolist(), (squares / count - mean * mean).clamp_min(1e-6).sqrt().tolist()


def _vary(batch: torch.Tensor, flip: bool, shifts: np.random.RandomState) -> torch.Tensor:
    """每次看都稍微变一变：左右翻转、平移几个像素、亮一点暗一点。"""
    if flip:
        flipped = torch.rand(len(batch), device=batch.device) < 0.5
        batch = torch.where(flipped[:, None, None, None], batch.flip(3), batch)
    wide = F.pad(batch, (_SHIFT,) * 4, mode="replicate")
    top, left = shifts.randint(0, 2 * _SHIFT + 1, 2)
    batch = wide[:, :, top : top + CROP_SIZE, left : left + CROP_SIZE]
    return batch * (0.8 + 0.4 * torch.rand(len(batch), 1, 1, 1, device=batch.device))


def fit(
    crops: np.ndarray, picked: np.ndarray, *, flip: bool, device: str,
    check: Callable[[], None], on_epoch: Callable[[], None],
) -> nn.Module:
    """crops：N x 64 x 64 x 3 的 uint8（BGR）。picked：每张是不是「挑出来的类别」，两类都要有。

    check：每一小批之前调一次，该停的时候它会抛异常。on_epoch：每看完一遍调一次。
    """
    torch.manual_seed(_SEED)
    shifts = np.random.RandomState(_SEED)
    images = torch.from_numpy(crops).permute(0, 3, 1, 2).contiguous().to(device)  # 一直是 uint8，轮到哪一批再转成小数
    answers = torch.from_numpy(picked).long().to(device)
    net = _Net(*_measure(images)).to(device)
    # 两类数量悬殊时，少的那类每个算得重一些，不然全猜成多的那类也不吃亏
    counts = torch.bincount(answers, minlength=2).tolist()
    weight = torch.tensor([len(answers) / (2 * count) for count in counts], dtype=torch.float32, device=device)
    optimizer = torch.optim.AdamW(net.parameters(), 2e-3, weight_decay=5e-4)
    schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, 4e-3, total_steps=EPOCHS * math.ceil(len(answers) / _BATCH))
    net.train()
    for _ in range(EPOCHS):
        for index in torch.randperm(len(answers), device=device).split(_BATCH):
            check()
            batch = _vary(images[index].float(), flip, shifts)
            loss = F.cross_entropy(net(batch), answers[index], weight=weight)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            schedule.step()
        on_epoch()
    return net.eval()


def export(net: nn.Module) -> bytes:
    """ONNX 文件的内容，见 app.clients.box_classifier 开头。"""
    # 新版 PyTorch 默认换了一种导出办法，要再装别的包，OpenCV 也不一定读得了；老版本没有这个选项
    options = {"dynamo": False} if "dynamo" in inspect.signature(torch.onnx.export).parameters else {}
    output = io.BytesIO()
    torch.onnx.export(
        _WithCertainty(net).cpu().eval(), torch.zeros(1, 3, CROP_SIZE, CROP_SIZE), output,
        input_names=["image"], output_names=["probability"], opset_version=12, **options,
    )
    return output.getvalue()


def release_memory() -> None:
    """训练占的显存还给别的程序。"""
    gc.collect()
    torch.cuda.empty_cache()
