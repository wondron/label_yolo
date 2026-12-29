"""读写小文件：写到一半断电也不会留下半个文件；Windows 上文件被别的程序占着时等一等。"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO, TypeVar

T = TypeVar("T")


def _patiently(action: Callable[[], T]) -> T:
    """杀毒软件、正在发送图片的请求会短暂占住文件，这时 Windows 拒绝打开、替换和删除。"""
    for attempt in range(10):
        try:
            return action()
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.03)
    raise AssertionError("走不到这里")


def atomic_write(path: Path, data: bytes, *, durable: bool = False) -> None:
    """用 data 换掉 path。durable：等数据真正写进磁盘再返回，人标的东西用它。"""
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with temporary.open("wb") as file:
            file.write(data)
            if durable:
                file.flush()
                os.fsync(file.fileno())
        _patiently(lambda: os.replace(temporary, path))
    finally:
        temporary.unlink(missing_ok=True)


def read_file(path: Path) -> bytes:
    return _patiently(path.read_bytes)


def open_file(path: Path) -> BinaryIO:
    """只看开头一点的时候用，不用整个读进来。"""
    return _patiently(lambda: path.open("rb"))


def remove_file(path: Path) -> bool:
    """本来就不在时返回 False。"""
    try:
        _patiently(path.unlink)
    except FileNotFoundError:
        return False
    return True
