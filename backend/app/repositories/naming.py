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


def readable(name: str) -> str:
    """Linux 上的文件名可以是任何字节，Windows 打包的中文名常常不是 UTF-8：显示不了的换成问号，免得存记录时出错。"""
    return name.encode("utf-8", "replace").decode("utf-8")


_NUMBER = re.compile(r"[0-9]+")


def natural_key(text: str) -> str:
    """数字按大小比：img2 排在 img10 前面。前面补零，比拆开来一段段比快。"""
    return _NUMBER.sub(lambda number: number.group().zfill(20), text.casefold())
