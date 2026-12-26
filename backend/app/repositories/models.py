"""models/<名字>.onnx：自动标注用的模型，一个项目可以放几个。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePath

from app.core.errors import AppError
from app.repositories.files import remove_file
from app.repositories.naming import slugify
from app.repositories.projects import Project


@dataclass(frozen=True, slots=True)
class ModelFile:
    name: str
    path: Path
    size_bytes: int
    added_at: str


class ModelsRepository:
    def list(self, project: Project) -> list[ModelFile]:
        """新加的在前。"""
        found = [self._describe(path) for path in project.models_dir.glob("*.onnx") if not path.name.startswith(".")]
        return sorted(found, key=lambda model: (model.added_at, model.name), reverse=True)

    def get(self, project: Project, name: str) -> ModelFile:
        try:
            return self._describe(project.models_dir / f"{name}.onnx")
        except FileNotFoundError as exc:
            raise AppError("MODEL_NOT_FOUND", f"没有模型「{name}」，可能已被删除") from exc

    def add(self, project: Project, file_name: str, source: Path) -> ModelFile:
        """把收下的文件挪进来；重名就在后面加编号。"""
        base = slugify(PurePath(file_name).stem, fallback="model")
        with project.lock:
            names = (base if n == 1 else f"{base}_{n}" for n in range(1, 10_000))
            path = next(path for name in names if not (path := project.models_dir / f"{name}.onnx").exists())
            os.replace(source, path)
        os.utime(path)  # 排序看的是放进来的时间，不是导出的时间
        return self._describe(path)

    def delete(self, project: Project, name: str) -> None:
        remove_file(self.get(project, name).path)

    @staticmethod
    def _describe(path: Path) -> ModelFile:
        stat = path.stat()
        added_at = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds")
        return ModelFile(path.stem, path, stat.st_size, added_at)
