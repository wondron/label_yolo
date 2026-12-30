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


def append_line(path: Path, line: bytes) -> None:
    """在已有的文件末尾添一行，真正写进磁盘再返回。上次写到一半停下的，另起一行接着写：坏的只有那半行。"""
    with _patiently(lambda: path.open("r+b")) as file:
        if file.seek(0, os.SEEK_END) > 0:
            file.seek(-1, os.SEEK_END)
            if file.read(1) != b"\n":
                file.write(b"\n")
        file.write(line + b"\n")
        file.flush()
        os.fsync(file.fileno())


def move_file(source: Path, target: Path) -> None:
    """在同一个盘里换个地方：要么过去了，要么没动，没有「搬了一半」。target 已经有了会被换掉，先看清楚再用。"""
    _patiently(lambda: os.replace(source, target))


def copy_file(source: Path, target: Path) -> None:
    """在同一个盘里再放一份，返回时已经稳妥了。target 已经有了会被换掉。

    先试硬链接：不用搬内容，几千个小文件也很快，断电也不会剩下写了一半的。不支持硬链接的盘（比如 U 盘常用的格式）
    就老实复制，等真正写进磁盘再返回。
    """
    try:
        os.link(source, target)  # 不用等一等再试：不支持的盘报的也可能是 PermissionError
    except OSError:
        atomic_write(target, read_file(source), durable=True)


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
