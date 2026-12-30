"""项目：一个项目就是一个文件夹，里面全是普通文件，没有数据库。

    project.json                    项目的名字、说明
    classes.txt                     每行一个类别，行号（从 0 开始）就是 YOLO 的类别编号
    batches/<批次>.json             一批图片是怎么来的
    images/<批次>/<图片>.jpg        图片
    labels/<批次>/<图片>.txt        标注，标准的 YOLO 格式；空文件表示图里没有目标
    labels/<批次>/<图片>.skip       这张跳过
    labels/<批次>/<图片>.auto       模型标的、还没人确认的框
    models/<模型>.onnx              自动标注用的模型
    auto_label.json                 上次自动标注选了什么
    label_check.jsonl               最近一次标注质检的结果
    classifiers/                    分类器：把一个类别的框分成两类
    exports/<名字>/                 导出的数据集
    .cache/                         上传中的文件和缩略图，没有任务在跑时可以删

有哪些项目记在数据目录的 projects.json 里；新拷进数据目录的项目文件夹会自动认出来。
"""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from app.core.errors import AppError
from app.repositories.files import atomic_write, read_file
from app.repositories.naming import slugify
from app.repositories.places import Places

logger = logging.getLogger("projects")

PROJECT_FILE = "project.json"
_REGISTRY_FILE = "projects.json"
_STARTED_AT = time.time()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class ProjectInfo:
    """project.json"""

    id: str
    name: str
    description: str
    created_at: str


class Project:
    """一个项目的文件夹：各样东西放在哪儿，和保护它们的锁。"""

    def __init__(self, root: Path, info: ProjectInfo) -> None:
        self.root = root
        self.info = info
        self.classes_file = root / "classes.txt"
        self.auto_label_file = root / "auto_label.json"
        self.label_check_file = root / "label_check.jsonl"
        self.batches_dir = root / "batches"
        self.images_dir = root / "images"
        self.labels_dir = root / "labels"
        self.models_dir = root / "models"
        self.classifiers_dir = root / "classifiers"
        self.exports_dir = root / "exports"
        self.uploads_dir = root / ".cache" / "uploads"
        self.thumbs_dir = root / ".cache" / "thumbs"
        # 「读出来、检查、再写回去」要一口气做完：标注文件、类别和批次都用这一把锁
        self.lock = threading.RLock()
        # 内存里的几份记录，都能从文件重新得到。标注文件 -> (修改时间, 大小, 每个框的类别)
        self.label_cache: dict[str, tuple[int, int, tuple[int, ...]]] = {}
        # 图片文件 -> (修改时间, 大小, 图片的宽高)；宽高是 None 表示读不出来
        self.size_cache: dict[str, tuple[int, int, tuple[int, int] | None]] = {}
        # 图片内容的指纹 -> 「批次/图片」，用来认出重复的图片；None 表示还没读
        self.image_hashes: dict[str, str] | None = None
        # 开始往另一批挪图片时加一，挪完再加一：单数就是正在挪。不拿锁读列表的，靠它知道读的中间有没有图片换了地方
        self.moves = 0

    @property
    def id(self) -> str:
        return self.info.id

    def prepare(self) -> None:
        """建好各个文件夹，确认能写，清掉上次没做完留下的东西。"""
        for directory in (
            self.batches_dir, self.images_dir, self.labels_dir, self.models_dir, self.classifiers_dir,
            self.exports_dir, self.uploads_dir, self.thumbs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        probe = self.uploads_dir / f"{uuid.uuid4().hex}.probe"
        probe.write_bytes(b"")
        probe.unlink()
        # 比本进程早的才是上次留下的：新的可能正在用
        for leftover in self.uploads_dir.iterdir():
            if leftover.is_file() and leftover.stat().st_mtime < _STARTED_AT:
                leftover.unlink(missing_ok=True)
        for leftover in self.exports_dir.glob(".*.tmp"):
            if leftover.is_dir() and leftover.stat().st_mtime < _STARTED_AT:
                shutil.rmtree(leftover, ignore_errors=True)

    def save_info(self) -> None:
        text = json.dumps(asdict(self.info), ensure_ascii=False, indent=2) + "\n"
        atomic_write(self.root / PROJECT_FILE, text.encode("utf-8"), durable=True)


@dataclass(frozen=True, slots=True)
class MissingProject:
    """登记过、现在打不开的项目，比如它在移动硬盘上。"""

    path: Path
    problem: str


class ProjectRegistry:
    def __init__(self, data_dir: Path, places: Places) -> None:
        self.data_dir = data_dir
        self._file = data_dir / _REGISTRY_FILE
        self._places = places
        self._lock = threading.RLock()
        self._paths: list[Path] = []
        # 用户移出列表的：还在数据目录里也不再自动加回来
        self._removed: list[Path] = []
        self._opened: dict[Path, Project] = {}
        self._missing: dict[Path, str] = {}

    def load(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            saved = json.loads(read_file(self._file).decode("utf-8"))
            self._paths = [Path(item) for item in saved.get("projects", [])]
            self._removed = [Path(item) for item in saved.get("removed", [])]
        except FileNotFoundError:
            pass
        except (ValueError, AttributeError, TypeError) as exc:
            # 只影响放在数据目录外面的项目，重新「打开」一次就回来了
            logger.warning("项目登记 %s 读不出来，从数据目录重新找：%s", self._file, exc)
        self.refresh()

    # -- 查 --------------------------------------------------------------------------------

    def refresh(self) -> None:
        """重新看一遍：登记过的还在不在，数据目录里有没有新拷进来的。"""
        with self._lock:
            known = set(self._paths) | set(self._removed)
            children = sorted(self.data_dir.iterdir()) if self.data_dir.is_dir() else []
            found = [child for child in children if child not in known and (child / PROJECT_FILE).is_file()]
            self._paths += found
            self._missing = {}
            for path in self._paths:
                if path in self._opened and (path / PROJECT_FILE).is_file():
                    continue
                self._opened.pop(path, None)
                try:
                    self._opened[path] = self._open(path)
                except (OSError, AppError) as exc:
                    self._missing[path] = exc.detail if isinstance(exc, AppError) else (exc.strerror or type(exc).__name__)
            if found:
                self._save()

    def list(self) -> tuple[list[Project], list[MissingProject]]:
        with self._lock:
            self.refresh()
            projects = [self._opened[path] for path in self._paths if path in self._opened]
            return projects, [MissingProject(path, problem) for path, problem in self._missing.items()]

    def get(self, project_id: str) -> Project:
        with self._lock:
            project = self._find(project_id)
            if project is None:
                self.refresh()
                project = self._find(project_id)
        if project is None:
            raise AppError("PROJECT_NOT_FOUND", "没有这个项目，可能已被移出列表")
        if not (project.root / PROJECT_FILE).is_file():
            raise AppError("PROJECT_UNAVAILABLE", f"项目的文件夹打不开了：{project.root}")
        return project

    def _find(self, project_id: str) -> Project | None:
        return next((project for project in self._opened.values() if project.id == project_id), None)

    # -- 改 --------------------------------------------------------------------------------

    def create(self, name: str, description: str, path_text: str | None) -> Project:
        with self._lock:
            root = self._check_free(self._places.resolve(path_text)) if path_text else self._default_folder(name)
            root.mkdir(parents=True, exist_ok=True)
            Project(root, ProjectInfo(uuid.uuid4().hex[:8], name, description, utc_now())).save_info()
            return self._add(root)

    def open_folder(self, path_text: str) -> Project:
        """把已有的项目文件夹加进列表。"""
        root = self._places.resolve(path_text)
        if not (root / PROJECT_FILE).is_file():
            raise AppError(
                "PROJECT_INVALID",
                "这个文件夹里没有 project.json，不是这里建的项目。要用已有的 YOLO 数据集，请先新建项目，再在「图片」页从文件夹导入",
            )
        with self._lock:
            return self._opened.get(root) or self._add(root)

    def update(self, project: Project, name: str | None, description: str | None) -> None:
        with project.lock:
            project.info = replace(
                project.info,
                name=project.info.name if name is None else name,
                description=project.info.description if description is None else description,
            )
            project.save_info()

    def remove(self, project: Project) -> None:
        """只移出列表，文件都留着；以后用「打开已有项目」加回来。"""
        with self._lock:
            self._paths = [path for path in self._paths if path != project.root]
            self._removed.append(project.root)
            self._opened.pop(project.root, None)
            self._save()
        logger.info("项目「%s」移出列表，文件还在 %s", project.info.name, project.root)

    # -- 内部 ------------------------------------------------------------------------------

    def _add(self, root: Path) -> Project:
        project = self._opened[root] = self._open(root)
        if root not in self._paths:
            self._paths.append(root)
        self._removed = [path for path in self._removed if path != root]
        self._save()
        logger.info("打开项目「%s」：%s", project.info.name, root)
        return project

    def _open(self, root: Path) -> Project:
        try:
            info = ProjectInfo(**json.loads(read_file(root / PROJECT_FILE).decode("utf-8")))
        except (ValueError, TypeError) as exc:
            raise AppError("PROJECT_INVALID", f"{root / PROJECT_FILE} 的内容不对，打不开这个项目") from exc
        project = Project(root, info)
        project.prepare()
        if self._find(info.id) is not None:  # 整个文件夹复制了一份：两份要分得开
            project.info = replace(info, id=uuid.uuid4().hex[:8])
            project.save_info()
        return project

    def _default_folder(self, name: str) -> Path:
        base = slugify(name, fallback="project")
        candidates = (self.data_dir / (base if n == 1 else f"{base}_{n}") for n in range(1, 10_000))
        return next(path for path in candidates if not path.exists())

    @staticmethod
    def _check_free(root: Path) -> Path:
        try:
            if (root / PROJECT_FILE).is_file():
                raise AppError("PROJECT_PATH_INVALID", "这个文件夹已经是一个项目，请用「打开已有项目」")
            if root.exists() and (not root.is_dir() or any(root.iterdir())):
                raise AppError("PROJECT_PATH_INVALID", "这个位置已经有文件了，请换一个空文件夹，或者填一个还不存在的")
        except (OSError, ValueError) as exc:  # 盘符不存在、路径里有不允许的字符
            raise AppError("PROJECT_PATH_INVALID", f"这个路径用不了：{getattr(exc, 'strerror', None) or exc}") from exc
        return root

    def _save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        saved = {"projects": [str(path) for path in self._paths], "removed": [str(path) for path in self._removed]}
        atomic_write(self._file, (json.dumps(saved, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
