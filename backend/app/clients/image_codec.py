"""图片的解码、转正和缩略图。

读写都经过内存里的字节：cv2.imread / cv2.imwrite 遇到带中文的 Windows 路径会悄悄失败。
"""

from __future__ import annotations

import io
from typing import BinaryIO

import cv2
import numpy as np
from PIL import Image

from app.core.constants import THUMB_JPEG_QUALITY, THUMB_LONG_SIDE
from app.core.errors import AppError

_ORIENTATION_TAG = 0x0112
_JPEG_START, _JPEG_END = b"\xff\xd8", b"\xff\xd9"


def decode_image(data: bytes, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    """像素（BGR）；坏图返回 None。不理会旋转标记：存下来的图片都已经转正了。"""
    if not data:
        return None
    try:
        return cv2.imdecode(np.frombuffer(data, np.uint8), flags | cv2.IMREAD_IGNORE_ORIENTATION)
    except cv2.error:  # 文件头写的尺寸大得离谱
        return None


def read_size(file: BinaryIO) -> tuple[int, int] | None:
    """(宽, 高)，和 decode_image 解出来的一样。只读文件头，比解码快一百倍；看不懂返回 None。"""
    try:
        with Image.open(file) as picture:
            return picture.size
    except Exception:  # Pillow 每种坏法都有自己的异常类型
        return None


def encode_jpeg(image: np.ndarray, quality: int) -> bytes:
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("图片压缩成 JPEG 失败")
    return data.tobytes()


def _orientation(data: bytes) -> int:
    """照片里的旋转标记（EXIF），1 是不用转。"""
    try:
        with Image.open(io.BytesIO(data)) as picture:
            return int(picture.getexif().get(_ORIENTATION_TAG, 1))
    except Exception:  # 没有标记、标记坏了：当作不用转，能不能解码由 decode_image 判断
        return 1


def _trimmed_jpeg(data: bytes) -> bytes | None:
    """去掉 JPEG 结尾后面多出来的东西，像素不变；图片本身就缺了一截的，返回 None。"""
    trimmed = data[: data.rfind(_JPEG_END) + len(_JPEG_END)]
    try:
        with Image.open(io.BytesIO(trimmed)) as picture:
            picture.load()  # 要完整地解一遍：缺了一截的 OpenCV 不报错，这里会
    except Exception:
        return None
    return trimmed


def _turn(image: np.ndarray, orientation: int) -> np.ndarray:
    if orientation in (5, 6, 7, 8):  # 先沿左上到右下的对角线翻，再左右或上下翻，凑出 90° 的几种
        image = cv2.transpose(image)
    flip = {2: 1, 3: -1, 4: 0, 6: 1, 7: -1, 8: 0}.get(orientation)
    return image if flip is None else cv2.flip(image, flip)


def upright(data: bytes, suffix: str, quality: int) -> tuple[bytes, str]:
    """检查图片能不能解码，返回要存的内容和扩展名。

    带旋转标记的照片把像素转正再存：浏览器认这个标记，有的训练程序不认，不转的话框和图会对不上。
    JPEG 要好好收尾（FF D9），不然 ultralytics 训练时会另写一份，写不了就整张丢掉：后面多了东西的（有的手机、摄像头会这样）
    去掉多的；缺了一截的，比如没下载完，OpenCV 照样解得出来，按解出来的样子重新存。
    别的原样存，一个字节也不改。
    """
    image = decode_image(data)
    if image is None:
        raise AppError("IMAGE_UNREADABLE", "这个文件不是图片，或者已经损坏")
    orientation = _orientation(data)
    if orientation in range(2, 9):
        return encode_jpeg(_turn(image, orientation), quality), ".jpg"
    if data.startswith(_JPEG_START) and not data.endswith(_JPEG_END):
        trimmed = _trimmed_jpeg(data)
        return (encode_jpeg(image, quality), ".jpg") if trimmed is None else (trimmed, suffix)
    return data, suffix


def make_thumbnail(data: bytes) -> bytes:
    # 按四分之一大小解码快好几倍，一般仍然比缩略图大
    image = decode_image(data, cv2.IMREAD_REDUCED_COLOR_4)
    if image is None or max(image.shape[:2]) < THUMB_LONG_SIDE:
        image = decode_image(data)
    if image is None:
        raise AppError("IMAGE_UNREADABLE", "这张图片读不出来，文件可能已经损坏")
    scale = THUMB_LONG_SIDE / max(image.shape[:2])
    if scale < 1:
        size = (max(1, round(image.shape[1] * scale)), max(1, round(image.shape[0] * scale)))
        image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    return encode_jpeg(image, THUMB_JPEG_QUALITY)
