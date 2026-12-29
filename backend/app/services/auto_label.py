"""让模型先标一遍，人来确认。

模型找到的框是「待确认」（ImageStatus.SUGGESTED）：人确认、改过或者不要，这张图才算标好。人已经标过、跳过的图片永远不动。
项目里有训练好的分类器时，模型的框再由它重新定一次类别，见 app.services.box_classifiers。
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections import Counter
from collections.abc import AsyncIterator, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path, PurePath

from app.clients.detector import EXPORT_COMMAND, OnnxDetector, read_class_names
from app.core.enums import ImageStatus, JobKind
from app.core.errors import AppError
from app.core.settings import ModelSettings
from app.repositories.batches import BatchesRepository
from app.repositories.choices import AutoLabelChoices, ChoicesRepository
from app.repositories.classes import ClassesRepository, same_name
from app.repositories.images import ImagesRepository
from app.repositories.labels import Box, LabelsRepository
from app.repositories.models import ModelFile, ModelsRepository
from app.repositories.projects import Project
from app.services.box_classifiers import BoxClassifiers, BoxSorter
from app.services.uploads import Upload, receive_file
from app.workers.jobs import Job, JobManager

logger = logging.getLogger("auto_label")

# 一张一张标的时候，模型用完再留这么久：标下一张不用重新等它加载，页面放着不管也不会一直占着显存
_KEEP_LOADED_SECONDS = 180.0


@dataclass(frozen=True, slots=True)
class ModelView:
    file: ModelFile
    classes: list[str]
    problem: str | None  # 用不了的原因


@dataclass(frozen=True, slots=True)
class DetectedImage:
    device: str
    boxes: list[Box]


def match_classes(model_names: Mapping[int, str], chosen: Mapping[str, int | None], ours: Sequence[str]) -> dict[int, int]:
    """模型的类别编号 -> 项目的类别编号，不要的不在里面。选过的照选的，没选过的按同名对上；页面上显示的是同一个规则。"""
    matched = {}
    for number, name in model_names.items():
        if name in chosen:
            class_id = chosen[name]
        else:
            class_id = next((index for index, other in enumerate(ours) if same_name(name, other)), None)
        if class_id is not None and class_id < len(ours):
            matched[number] = class_id
    return matched


class _LoadedModel:
    """给单张标注用的模型：第一次用时加载，文件换了重新加载，一阵子没用就放掉。"""

    def __init__(self, settings: ModelSettings) -> None:
        self._settings = settings
        self._lock = threading.Lock()  # 模型不能几个线程同时用，一次一张
        self._detector: OnnxDetector | None = None
        self._file: tuple[Path, int, int] | None = None
        self._timer: threading.Timer | None = None

    @contextmanager
    def use(self, path: Path) -> Iterator[OnnxDetector]:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            try:
                stat = path.stat()
                file = (path, stat.st_mtime_ns, stat.st_size)
                if self._detector is None or self._file != file:
                    self._detector = self._file = None  # 先还掉旧模型的显存
                    self._detector = OnnxDetector(path, use_gpu=self._settings.use_gpu, device_id=self._settings.device_id)
                    self._file = file
                yield self._detector
            finally:
                timer = threading.Timer(_KEEP_LOADED_SECONDS, self._release)
                timer.args = (timer,)
                timer.daemon = True
                timer.start()
                self._timer = timer

    def close(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = self._detector = self._file = None

    def _release(self, timer: threading.Timer) -> None:
        with self._lock:
            if self._timer is timer:  # 等锁的时候没有人又用过它
                self._timer = self._detector = self._file = None


class AutoLabel:
    def __init__(
        self, batches: BatchesRepository, images: ImagesRepository, labels: LabelsRepository, classes: ClassesRepository,
        models: ModelsRepository, choices: ChoicesRepository, box_classifiers: BoxClassifiers, jobs: JobManager,
        settings: ModelSettings,
    ) -> None:
        self._batches = batches
        self._images = images
        self._labels = labels
        self._classes = classes
        self._models = models
        self._choices = choices
        self._box_classifiers = box_classifiers
        self._jobs = jobs
        self._settings = settings
        self._loaded = _LoadedModel(settings)
        # 模型文件 -> 它认识的类别或者用不了的原因；打开一次要零点几秒，记下来
        self._described: dict[tuple[Path, str, int], tuple[list[str], str | None]] = {}

    def close(self) -> None:
        self._loaded.close()

    # -- 模型 ------------------------------------------------------------------------------

    def models(self, project: Project) -> list[ModelView]:
        return [self._view(model) for model in self._models.list(project)]

    async def add_model(
        self, project: Project, *, file_name: str, declared_size: int | None, body: AsyncIterator[bytes]
    ) -> ModelView:
        suffix = PurePath(file_name).suffix.lower()
        if suffix != ".onnx":
            hint = f"。这是 PyTorch 模型，请先转换：{EXPORT_COMMAND}" if suffix == ".pt" else ""
            raise AppError("UNSUPPORTED_FILE", f"模型要用 ONNX 格式（扩展名 .onnx）{hint}")
        upload = await receive_file(
            project, body, suffix="onnx", limit=self._settings.max_model_bytes, declared_size=declared_size
        )
        return await asyncio.to_thread(self._accept_model, project, file_name, upload)

    def _accept_model(self, project: Project, file_name: str, upload: Upload) -> ModelView:
        try:
            read_class_names(upload.path)  # 用不了的不收
            return self._view(self._models.add(project, file_name, upload.path))
        finally:
            upload.discard()  # 收下了的已经挪走，这里什么也不做

    def delete_model(self, project: Project, name: str) -> None:
        self._loaded.close()  # 正开着的文件 Windows 不让删
        self._models.delete(project, name)

    def _view(self, model: ModelFile) -> ModelView:
        key = (model.path, model.added_at, model.size_bytes)
        if key not in self._described:
            try:
                self._described[key] = (read_class_names(model.path), None)
            except AppError as exc:
                if exc.code != "MODEL_INVALID":  # 没装 onnxruntime：装好以后就不是这样了，不记
                    return ModelView(model, [], exc.detail)
                self._described[key] = ([], exc.detail)
        classes, problem = self._described[key]
        return ModelView(model, classes, problem)

    # -- 选择 ------------------------------------------------------------------------------

    def choices(self, project: Project) -> AutoLabelChoices:
        """现在选的；没选过就用最近放进来的模型。"""
        saved = self._choices.load(project) or AutoLabelChoices(None, self._settings.confidence)
        count = len(self._classes.list(project))
        known = {name: number for name, number in saved.class_map.items() if number is None or number < count}
        names = [model.name for model in self._models.list(project)]
        return replace(saved, class_map=known, model=saved.model if saved.model in names else next(iter(names), None))

    def save_choices(self, project: Project, *, model: str, confidence: float, class_map: Mapping[str, int | None]) -> ModelFile:
        file = self._models.get(project, model)
        with project.lock:  # 对好以后、写进去之前，不能有人把类别删了
            count = len(self._classes.list(project))
            if any(number is not None and number >= count for number in class_map.values()):
                raise AppError("CLASS_NOT_FOUND", "类别对应里有不存在的类别，请刷新页面后重选")
            self._choices.save(project, AutoLabelChoices(file.name, confidence, dict(class_map)))
        return file

    def forget_class(self, project: Project, class_id: int) -> None:
        """类别被删了：以后新加的类别会用到同一个编号，不能接着用给旧类别选的对应。"""
        saved = self._choices.load(project)
        if saved is not None and class_id in saved.class_map.values():
            kept = {name: number for name, number in saved.class_map.items() if number != class_id}
            self._choices.save(project, replace(saved, class_map=kept))

    # -- 标一整批 --------------------------------------------------------------------------

    def start(
        self, project: Project, *, model: str, confidence: float, class_map: Mapping[str, int | None], keys: Sequence[str]
    ) -> Job:
        file = self.save_choices(project, model=model, confidence=confidence, class_map=class_map)
        images = [(key, name) for key in dict.fromkeys(keys) for name in self._undecided(project, key)]
        if not images:
            raise AppError("NOTHING_TO_LABEL", "选的图片都已经标过或跳过了，没有要模型标的")
        return self._jobs.submit(Job(
            kind=JobKind.AUTO_LABEL, project_id=project.id, title="自动标注", subject=file.name,
            work=lambda job: self._run(project, file, confidence, class_map, images, job),
            batches=frozenset(keys), total=len(images),
        ))

    def _undecided(self, project: Project, key: str) -> list[str]:
        """人还没拿主意的图片；模型以前标过、没确认的会重新标。"""
        self._batches.get(project, key)
        decided = {
            name for name, state in self._labels.scan(project, key).items() if state.status is not ImageStatus.SUGGESTED
        }
        return [name for name in self._images.list(project, key) if name not in decided]

    def _run(
        self, project: Project, file: ModelFile, confidence: float, class_map: Mapping[str, int | None],
        images: list[tuple[str, str]], job: Job,
    ) -> str:
        job.note = "正在加载模型"
        # 局部变量：从这里返回时，模型和它占的显存一起还掉
        detector = OnnxDetector(file.path, use_gpu=self._settings.use_gpu, device_id=self._settings.device_id)
        classes = self._match(project, detector, class_map)
        names = self._classes.list(project)
        sorter = self._box_classifiers.sorter(project, set(classes.values()))
        job.note = f"用 {detector.device} 运行"
        labelled = boxes = 0
        picked: Counter[int] = Counter()
        for key, name in images:
            job.check()
            found, found_picked = self._label(project, detector, confidence, classes, sorter, key, name)
            labelled += found > 0
            boxes += found
            picked += found_picked
            job.done += 1
        sorted_out = "".join(f"，分类器挑出 {picked[class_id]} 个「{names[class_id]}」" for class_id in sorter.picked_classes)
        return f"看了 {len(images)} 张，在 {labelled} 张里标出 {boxes} 个框{sorted_out}，等你确认"

    def _match(self, project: Project, detector: OnnxDetector, chosen: Mapping[str, int | None]) -> dict[int, int]:
        classes = match_classes(detector.names, chosen, self._classes.list(project))
        if not classes:
            raise AppError("CLASSES_NOT_MAPPED", "模型的类别和项目的类别一个也没对上。请到「自动标注」页选好对应")
        return classes

    def _label(
        self, project: Project, detector: OnnxDetector, confidence: float, classes: Mapping[int, int], sorter: BoxSorter,
        key: str, name: str,
    ) -> tuple[int, Counter[int]]:
        """返回标了几个框、分类器挑出来的各几个。模型在算的时候不占着锁，人照常能保存。"""
        image = self._images.read(project, key, name)
        if image is None:
            logger.warning("%s/%s 不在了或者坏了，跳过", key, name)
            return 0, Counter()
        found, picked = sorter.sort(image, detector.detect(image, confidence, classes))
        boxes = [Box(**asdict(detection)) for detection in found]
        with project.lock:
            if max(sorter.class_ids.union(classes.values())) >= len(self._classes.list(project)):
                raise AppError("CLASS_NOT_FOUND", "标到一半有类别被删除了，已经停下；请重新选择类别对应再开始")
            return (len(boxes), picked) if self._labels.suggest(project, key, name, boxes) else (0, Counter())

    # -- 标一张 ----------------------------------------------------------------------------

    def detect_image(
        self, project: Project, key: str, name: str, *, model: str, confidence: float, class_map: Mapping[str, int | None]
    ) -> DetectedImage:
        """模型在这张图里找到的框。什么也不写：由页面放进画布，这样能撤销，保存时也照样检查有没有别人改过。"""
        file = self._models.get(project, model)
        self._images.path(project, key, name)
        image = self._images.read(project, key, name)
        if image is None:
            raise AppError("IMAGE_UNREADABLE", "这张图片读不出来，文件可能已经损坏")
        with self._loaded.use(file.path) as detector:
            classes = self._match(project, detector, class_map)
            found = detector.detect(image, confidence, classes)
            device = detector.device
        found, _ = self._box_classifiers.sorter(project, set(classes.values())).sort(image, found)
        return DetectedImage(device, [Box(**asdict(detection)) for detection in found])

    # -- 成批确认、清掉 --------------------------------------------------------------------

    def confirm(self, project: Project, keys: Iterable[str]) -> int:
        """把这几批里待确认的都原样当成标好了，返回张数。"""
        class_count = len(self._classes.list(project))
        confirmed = 0
        for key, name in self._suggested(project, keys):
            with project.lock:  # 一张一张来，中间别的窗口能插进来保存
                annotation = self._labels.read(project, key, name)
                if annotation.status is not ImageStatus.SUGGESTED:  # 刚刚有人处理过了
                    continue
                if any(box.class_id >= class_count for box in annotation.boxes):
                    raise AppError("LABEL_FILE_INVALID", f"{name} 的待确认框用到了不存在的类别，请打开这张图检查一下")
                self._labels.write(
                    project, key, name, version=annotation.version, status=ImageStatus.DONE, boxes=annotation.boxes
                )
            confirmed += 1
        return confirmed

    def clear(self, project: Project, keys: Iterable[str]) -> int:
        """不要模型标的框，变回没标过，返回张数。人标的不动。"""
        found = self._suggested(project, keys)
        for key, name in found:
            self._labels.suggest(project, key, name, [])
        return len(found)

    def _suggested(self, project: Project, keys: Iterable[str]) -> list[tuple[str, str]]:
        found = []
        for key in dict.fromkeys(keys):
            self._batches.get(project, key)
            states = self._labels.scan(project, key)
            found += [
                (key, name) for name in self._images.list(project, key)
                if name in states and states[name].status is ImageStatus.SUGGESTED
            ]
        return found
