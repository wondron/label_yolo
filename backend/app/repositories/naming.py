"""给文件和文件夹起名字，以及按人习惯的顺序排名字。"""

from __future__ import annotations

import re
import unicodedata

# Windows 不许用这些当文件名，带扩展名也不行
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{device}{n}" for device in ("COM", "LPT") for n in range(1, 10))}


def slugify(text: str, *, limit: int = 40, fallback: str = "item") -> str:
    """只留字母（任何文字）、数字、_ 和 -：「厨房 01」-> 厨房_01。

    结果会成为路径的一部分，所以绝不会有分隔符和点；YOLO 也从这些名字推算标注文件的位置，不能有空格。
    """
    slug = re.sub(r"[^\w-]+", "_", unicodedata.normalize("NFC", text)).strip("_")[:limit].strip("_") or fallback
    return f"{slug}_" if slug.upper() in _RESERVED else slug


def natural_key(text: str) -> list[str | int]:
    """数字按大小比：img2 排在 img10 前面。"""
    parts = re.split(r"([0-9]+)", text.casefold())
    return [int(part) if index % 2 else part for index, part in enumerate(parts)]
