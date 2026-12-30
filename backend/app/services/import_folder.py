"""从服务器上的一个文件夹导入图片，连同已有的 YOLO 标注。图片复制进项目，原来的文件夹不动。

认得两种放法：images/ 和 labels/ 两个平行的文件夹（下面可以再分 train、val），或者 txt 和图片放在一起。
类别名从 classes.txt 或 data.yaml 里找，按名字和项目的类别对上。
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path

import yaml

from app.core.constants import CLASS_NAME_MAX, IMAGE_SUFFIXES
from app.core.enums import BatchKind, ImageStatus, JobKind, UnknownClasses
from app.core.errors import AppError
from app.core.settings import ImportSettings
from app.repositories.batches import BatchesRepository, BatchRecord
from app.repositories.classes import ClassesRepository, same_name
from app.repositories.files import read_file
from app.repositories.labels import Box, LabelsRepository, box_from_line
from app.repositories.naming import natural_key, readable
from app.repositories.places import Places
from app.repositories.projects import Project
from app.services.import_images import ImportImages, new_batch
from app.workers.jobs import Job, JobManager


def find_images(root: Path, check: Callable[[], None], allows: Callable[[Path], bool]) -> tuple[list[Path], list[Path]]:
    """里面全部图片，包括子文件夹；点开头的文件夹是别的程序的缓存，不看。

    服务器上的数据集常用软链接拼起来，所以链接也跟着进去。链接到没有开放的位置（allows 说了算）的不进，另外列出来。
    """
    found, refused = [], []
    seen: set[Path] = set()  # 链接可能绕回来
    for folder, folders, files in os.walk(root, followlinks=True):
        check()
        real = Path(folder).resolve()
        if real in seen or not allows(real):
            folders.clear()
            if real not in seen:
                refused.append(Path(folder))
            continue
        seen.add(real)
        folders[:] = [name for name in folders if not name.startswith(".")]
        found += [Path(folder, name) for name in files if Path(name).suffix.lower() in IMAGE_SUFFIXES]
    return sorted(found, key=lambda path: natural_key(str(path))), refused


def find_label(image: Path) -> Path | None:
    """YOLO 的规矩：路径里最后一个 images 换成 labels。也认和图片放在一起的 txt。"""
    parts = image.parts
    candidates = [image.with_suffix(".txt")]
    for index in range(len(parts) - 2, -1, -1):
        if parts[index].lower() == "images":  # Linux 分大小写：Images 旁边是 Labels
            sibling = {"images": "labels", "Images": "Labels", "IMAGES": "LABELS"}.get(parts[index], "labels")
            candidates.insert(0, Path(*parts[:index], sibling, *parts[index + 1 :]).with_suffix(".txt"))
            break
    return next((path for path in candidates if path.is_file()), None)


def _tidy(name: str) -> str:
    return " ".join(name.split())[:CLASS_NAME_MAX]


def read_dataset_classes(root: Path) -> dict[int, str]:
    """数据集自己的类别：编号 -> 名字。找不到就是空的。"""
    folders = [root, root / "labels", *([root.parent] if root.name.lower() == "images" else [])]
    for folder in folders:
        try:
            lines = read_file(folder / "classes.txt").decode("utf-8-sig").rstrip().splitlines()
            return {index: _tidy(line) for index, line in enumerate(lines) if line.strip()}
        except (OSError, UnicodeDecodeError):
            pass
    for folder in folders:
        for path in sorted([*folder.glob("*.yaml"), *folder.glob("*.yml")]):
            try:
                names = (yaml.safe_load(read_file(path).decode("utf-8-sig")) or {}).get("names")
                items = names.items() if isinstance(names, dict) else enumerate(names)
                return {int(index): _tidy(str(name)) for index, name in items if str(name).strip()}
            except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError):
                continue  # 不是数据集的 yaml
    return {}


def _cut_to_image(parts: list[str]) -> list[str]:
    """框伸到图片外面的部分切掉。

    有的数据集连画面外面的身体也框进来（比如 CrowdHuman），ultralytics 训练时照用，这里不能当成坏的不要：不要就是漏标。
    只管中心在图片里的。中心在外面的，多半写的是像素，不是比例：原样留着，box_from_line 不会要它。
    """
    try:
        x, y, width, height = map(float, parts[1:])
    except ValueError:
        return parts
    if not (0 <= x <= 1 and 0 <= y <= 1):
        return parts
    left, right = max(x - width / 2, 0.0), min(x + width / 2, 1.0)
    top, bottom = max(y - height / 2, 0.0), min(y + height / 2, 1.0)
    return [parts[0], *map(str, ((left + right) / 2, (top + bottom) / 2, right - left, bottom - top))]


def read_boxes(data: bytes) -> Iterator[Box | None]:
    """每行一个框，看不懂的行给 None。分割标注（一圈点）取它的外接矩形；带置信度的不要那一列；伸到图片外面的切掉。"""
    for line in data.decode("utf-8-sig", errors="replace").splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) >= 7 and len(parts) % 2:
            try:
                points = [float(part) for part in parts[1:]]
            except ValueError:
                yield None
                continue
            left, right, top, bottom = min(points[::2]), max(points[::2]), min(points[1::2]), max(points[1::2])
            parts = [parts[0], *map(str, ((left + right) / 2, (top + bottom) / 2, right - left, bottom - top))]
        yield box_from_line(_cut_to_image(parts[:5]), (5,)) if len(parts) in (5, 6) else None


class _ClassMatcher:
    """数据集的类别编号 -> 项目的类别编号，用到哪个才对哪个：带 80 个类别名、只用了一个的数据集只会加一个。"""

    def __init__(self, project: Project, classes: ClassesRepository, theirs: dict[int, str], unknown: UnknownClasses) -> None:
        self._project = project
        self._classes = classes
        self._theirs = theirs
        self._unknown = unknown
        self._known: dict[int, int | None] = {}
        self.added: list[str] = []

    def __call__(self, class_id: int) -> int | None:
        if class_id not in self._known:
            self._known[class_id] = self._match(class_id)
        return self._known[class_id]

    def _match(self, class_id: int) -> int | None:
        ours = self._classes.list(self._project)
        if not self._theirs:  # 没写类别名：只能当作编号和项目的一样
            return class_id if class_id < len(ours) else None
        name = self._theirs.get(class_id)
        if name is None:
            return None
        same = next((index for index, other in enumerate(ours) if same_name(name, other)), None)
        if same is not None or self._unknown is UnknownClasses.DROP:
            return same
        self.added.append(name)
        return len(self._classes.add(self._project, [name])) - 1


class ImportFolder:
    def __init__(
        self, batches: BatchesRepository, labels: LabelsRepository, classes: ClassesRepository,
        import_images: ImportImages, jobs: JobManager, places: Places, settings: ImportSettings,
    ) -> None:
        self._places = places
        self._batches = batches
        self._labels = labels
        self._classes = classes
        self._import_images = import_images
        self._jobs = jobs
        self._settings = settings

    def start(self, project: Project, path_text: str, unknown: UnknownClasses) -> Job:
        root = self._places.resolve(path_text)
        if not root.is_dir():
            raise AppError("FOLDER_NOT_FOUND", f"没有这个文件夹：{root}")
        if root == project.root or project.root in root.parents or root in project.root.parents:
            raise AppError("FOLDER_NOT_FOUND", "这个文件夹和项目自己的文件夹是套在一起的，请选别的文件夹")
        record = new_batch(readable(root.name or str(root)), BatchKind.FOLDER)
        return self._jobs.submit(Job(
            kind=JobKind.FOLDER, project_id=project.id, title="从文件夹导入", subject=readable(str(root)),
            work=lambda job: self._run(project, record, root, unknown, job), batches=frozenset({record.key}),
        ))

    def _run(self, project: Project, record: BatchRecord, root: Path, unknown: UnknownClasses, job: Job) -> str:
        files, refused = find_images(root, job.check, self._places.allows)
        unseen = f"有 {len(refused)} 个子文件夹链接到没有开放的位置，没有看：{readable(str(refused[0]))}" if refused else None
        if not files:
            raise AppError("FOLDER_EMPTY", f"这个文件夹里没有图片：{readable(str(root))}" + (f"；{unseen}" if unseen else ""))
        job.total = len(files)
        match = _ClassMatcher(project, self._classes, read_dataset_classes(root), unknown)
        tally: Counter[str] = Counter()
        self._batches.save(project, record)
        try:
            for path in files:
                job.check()
                self._import_one(project, record, path, match, tally)
                job.done += 1
        finally:
            if not tally["图片"]:  # 全是重复的或者坏的：不留一个空批次
                self._batches.delete(project, record)
        if tally["坏图"] == len(files):
            raise AppError("IMAGE_UNREADABLE", f"找到 {len(files)} 个图片文件，一张也读不出来")
        return self._report(tally, match.added) + (f"；{unseen}" if unseen else "")

    def _import_one(
        self, project: Project, record: BatchRecord, path: Path, match: _ClassMatcher, tally: Counter[str]
    ) -> None:
        try:
            data = None if path.stat().st_size > self._settings.max_image_bytes else read_file(path)
        except OSError:  # 断了的链接、没有权限看、刚被删掉
            data = None
        if data is None:
            tally["坏图"] += 1
            return
        try:
            stored = self._import_images.store(project, record.key, path.name, data)
        except AppError as exc:
            if exc.code != "IMAGE_UNREADABLE":
                raise
            tally["坏图"] += 1
            return
        tally["重复" if stored.duplicate else "图片"] += 1
        label = find_label(path)
        if label is None:
            return
        # 重复的图片也补上标注，但只在它还没有人标过的时候
        current = self._labels.read(project, stored.batch, stored.name)
        if current.status not in (ImageStatus.PENDING, ImageStatus.SUGGESTED):
            return
        boxes = []
        for box in read_boxes(read_file(label)):
            class_id = None if box is None else match(box.class_id)
            if box is None or class_id is None:
                tally["没要的框"] += 1
            else:
                boxes.append(Box(class_id, box.x1, box.y1, box.x2, box.y2))
        self._labels.write(
            project, stored.batch, stored.name, version=current.version, status=ImageStatus.DONE, boxes=boxes,
            durable=False,
        )
        tally["标注"] += 1

    def _report(self, tally: Counter[str], added: list[str]) -> str:
        parts = [f"导入 {tally['图片']} 张图片，{tally['标注']} 张带标注"]
        if added:
            parts.append(f"新加了类别：{'、'.join(added)}")
        if tally["重复"]:
            parts.append(f"{tally['重复']} 张项目里已经有了，没有重复导入")
        if tally["坏图"]:
            parts.append(f"{tally['坏图']} 张读不出来或者太大，跳过了")
        if tally["没要的框"]:
            parts.append(f"{tally['没要的框']} 个框没有要（格式不对，或者类别对不上）")
        return "；".join(parts)
