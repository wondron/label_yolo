"""服务器上的哪些位置可以用：从文件夹导入、把项目放在别处、打开已有的项目，路径都要先过这里。

页面多半是在别的电脑上打开的，所以还要能一层一层地看服务器上有哪些文件夹，让人选，而不是凭记忆打路径。
"""

from __future__ import annotations

import os
import re
import string
from dataclasses import dataclass
from pathlib import Path

from app.core.constants import IMAGE_SUFFIXES
from app.core.errors import AppError
from app.repositories.naming import natural_key, readable

_MAX_FOLDERS = 2000
PATH_EXAMPLE = r"D:\datasets\street" if os.name == "nt" else "/data/datasets/street"


@dataclass(frozen=True, slots=True)
class FolderView:
    path: str | None  # None：最上面一层，列的是能从哪儿开始看
    parent: str | None  # 上一层；空字符串是回到最上面那张列表，None 是上面没有了
    folders: list[tuple[str, str]]  # (名字, 完整路径)
    images: int  # 直接放在这个文件夹里的图片数，不算子文件夹


class Places:
    def __init__(self, roots: tuple[Path, ...] | None) -> None:
        """roots：只许用这些文件夹和它们下面的；None 是不限。"""
        self._roots = None if roots is None else tuple(root.resolve() for root in roots)

    def resolve(self, text: str) -> Path:
        """人填的路径。资源管理器的「复制文件地址」会在两边加引号。"""
        text = text.strip().strip('"')
        if os.name != "nt" and re.match(r"[A-Za-z]:[\\/]|\\\\", text):
            raise AppError(
                "PATH_INVALID", "这是 Windows 电脑上的路径，而这里要的是服务器上的文件夹。你电脑里的图片，请用「上传」传上来"
            )
        try:
            path = Path(text)
            if not path.is_absolute():
                raise AppError("PATH_INVALID", f"请填服务器上的完整路径，例如 {PATH_EXAMPLE}")
            path = path.resolve()  # 先弄清楚 .. 和符号链接到底指向哪儿，再看许不许
        except (OSError, ValueError, RuntimeError) as exc:
            raise AppError("PATH_INVALID", f"这个路径用不了：{text}") from exc
        if not self.allows(path):
            allowed = "、".join(map(str, self._roots)) or "（还没有设）"
            raise AppError(
                "PATH_NOT_ALLOWED", f"没有开放这个位置。现在能用的是：{allowed}。要加别的，在 config.local.yaml 的 allowed_roots 里写上"
            )
        return path

    def allows(self, path: Path) -> bool:
        """path 已经弄清楚了指向哪儿。"""
        return self._roots is None or any(root == path or root in path.parents for root in self._roots)

    def browse(self, text: str | None) -> FolderView:
        if not text:
            starts = self._starts()
            if len(starts) != 1:
                return FolderView(None, None, [(str(path), str(path)) for path in starts], 0)
            text = str(starts[0])
        path = self.resolve(text)
        folders, images = [], 0
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    if entry.name.startswith((".", "$")):
                        continue
                    if os.path.splitext(entry.name)[1].lower() in IMAGE_SUFFIXES:
                        images += 1
                    elif _is_folder(entry) and readable(entry.path) == entry.path:  # 名字不是 UTF-8 的，页面没法原样传回来
                        folders.append((entry.name, entry.path))
        except NotADirectoryError as exc:
            raise AppError("FOLDER_NOT_FOUND", f"这不是文件夹：{path}") from exc
        except FileNotFoundError as exc:
            raise AppError("FOLDER_NOT_FOUND", f"没有这个文件夹：{path}") from exc
        except PermissionError as exc:
            raise AppError("FOLDER_NOT_FOUND", f"没有权限看这个文件夹：{path}") from exc
        folders.sort(key=lambda folder: natural_key(folder[0]))
        return FolderView(str(path), self._parent(path), folders[:_MAX_FOLDERS], images)

    def _starts(self) -> list[Path]:
        if self._roots is not None:
            return [root for root in self._roots if root.is_dir()]
        if os.name == "nt":
            return [drive for letter in string.ascii_uppercase if (drive := Path(f"{letter}:\\")).exists()]
        return [Path("/")]

    def _parent(self, path: Path) -> str | None:
        at_the_top = path.parent == path or (self._roots is not None and path in self._roots)
        if not at_the_top:
            return str(path.parent)
        return None if len(self._starts()) == 1 else ""  # 只有一个起点时，最上面就是它自己


def _is_folder(entry: os.DirEntry[str]) -> bool:
    try:
        return entry.is_dir()
    except OSError:  # 断了的链接
        return False
