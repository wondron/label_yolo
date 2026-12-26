"""classes.txt：每行一个类别，行号（从 0 开始）就是 YOLO 的类别编号。

标注文件里存的是编号，所以一行都不能挪位置：类别只能加在最后、改名，和删除没用过的最后一个。
"""

from __future__ import annotations

from collections.abc import Iterable

from app.core.errors import AppError
from app.repositories.files import atomic_write, read_file
from app.repositories.projects import Project


def same_name(a: str, b: str) -> bool:
    """Person 和 person 当成同一个：写成两个类别多半是手误。"""
    return a.strip().casefold() == b.strip().casefold()


class ClassesRepository:
    def list(self, project: Project) -> list[str]:
        """类别名，下标就是编号。"""
        try:
            text = read_file(project.classes_file).decode("utf-8-sig")  # 记事本存的可能带 BOM
        except FileNotFoundError:
            return []
        except UnicodeDecodeError as exc:
            raise AppError("CLASSES_FILE_INVALID", "classes.txt 不是 UTF-8 编码，请另存为 UTF-8 后重试") from exc
        names = [line.strip() for line in text.rstrip().splitlines()]
        for number, name in enumerate(names, start=1):
            if not name:
                raise AppError("CLASSES_FILE_INVALID", f"classes.txt 第 {number} 行是空的，请补上类别名或删掉这一行")
        return names

    def add(self, project: Project, added: Iterable[str]) -> list[str]:
        with project.lock:
            names = self.list(project)
            for name in added:
                self._check_free(names, name)
                names.append(name)
            return self._save(project, names)

    def rename(self, project: Project, class_id: int, name: str) -> list[str]:
        with project.lock:
            names = self.list(project)
            self._check_exists(names, class_id)
            self._check_free(names[:class_id] + names[class_id + 1 :], name)
            names[class_id] = name
            return self._save(project, names)

    def remove_last(self, project: Project, class_id: int, used: int) -> list[str]:
        """used：还有几个框用着它，由调用的人在同一把锁里数好。"""
        with project.lock:
            names = self.list(project)
            self._check_exists(names, class_id)
            if class_id != len(names) - 1:
                raise AppError("CLASS_IN_USE", "只能删除最后一个类别：删掉中间的，后面类别的编号就全错位了。可以改名代替")
            if used:
                raise AppError("CLASS_IN_USE", f"「{names[class_id]}」还有 {used} 个框在用（包括模型标的、没确认的），不能删除")
            return self._save(project, names[:-1])

    @staticmethod
    def _check_exists(names: list[str], class_id: int) -> None:
        if class_id >= len(names):
            raise AppError("CLASS_NOT_FOUND", f"没有编号是 {class_id} 的类别，请刷新页面")

    @staticmethod
    def _check_free(names: list[str], name: str) -> None:
        if any(same_name(name, other) for other in names):
            raise AppError("CLASS_NAME_EXISTS", f"类别「{name}」已经有了")

    @staticmethod
    def _save(project: Project, names: list[str]) -> list[str]:
        atomic_write(project.classes_file, "".join(f"{name}\n" for name in names).encode("utf-8"), durable=True)
        return names
