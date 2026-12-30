"""框分类器：看框里的样子，把一个类别的框分成两类，比如从人头里挑出后脑勺。

拿人标好的框训练。训练好以后，模型先标的框由它重新定类别，见 app.services.auto_label；人标过的图片它不碰。
"""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import math
import random
import zipfile
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from types import ModuleType

import numpy as np

from app.clients.box_classifier import CROP_SCALE, CROP_SIZE, BoxModel, cut
from app.clients.detector import Detection, strongest
from app.core.constants import CLASSIFIER_THRESHOLD_DIGITS
from app.core.enums import ClassifierKind, ImageStatus, JobKind, SplitMode
from app.core.errors import AppError
from app.core.settings import ModelSettings
from app.repositories.batches import BatchesRepository
from app.repositories.classes import ClassesRepository
from app.repositories.classifiers import BoxPair, CertaintyPair, Classifier, ClassifiersRepository, Training
from app.repositories.images import ImagesRepository
from app.repositories.labels import Box, LabelsRepository
from app.repositories.projects import Project, utc_now
from app.services.export_dataset import split_images
from app.workers.jobs import Job, JobManager

logger = logging.getLogger("classifiers")

MIN_BOXES = 20  # 每个类别至少要有这么多个够大的框
_MIN_TRAIN_BOXES = 10  # 留出检验用的以后，每个类别至少还剩这么多
_MAX_BOXES = 10_000  # 每个类别最多用这么多，再多主要是更慢
_VAL_RATIO = 0.2
_SEED = 0  # 标注不变，每次用的框就不变
_TABLE = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99)  # 检验的结果按这几个阈值列成表

# 训练要另外装的：导入时叫什么，和人怎么叫它
_TRAINING_PACKAGES = {"torch": "PyTorch", "onnx": "onnx"}


@dataclass(frozen=True, slots=True)
class CheckResult:
    """在某个阈值下，留作检验的框里两个类别各认对了几个。"""

    threshold: float
    base_right: int
    picked_right: int


@dataclass(frozen=True, slots=True)
class ClassifierView:
    classifier: Classifier
    problem: str | None  # 自动标注时用不了它的原因
    current: CheckResult | None  # 按现在的阈值；还没训练是 None
    table: list[CheckResult]
    warning: str | None  # 训练好了，但有件事应该让人知道


@dataclass(frozen=True, slots=True)
class BatchBoxes:
    """一批图片里，两个类别各有几个标好的框、其中几个够大。"""

    batch: str
    total: BoxPair
    large: BoxPair


@dataclass(frozen=True, slots=True)
class _Picture:
    batch: str
    name: str
    boxes: list[Box]  # 这张图上要用的框


@dataclass(frozen=True, slots=True)
class _Crops:
    images: int  # 从几张图上剪的
    pixels: np.ndarray  # 小图，N x 边长 x 边长 x 3，uint8
    picked: np.ndarray  # 每张是不是「挑出来的类别」，bool

    @property
    def boxes(self) -> BoxPair:
        picked = int(self.picked.sum())
        return BoxPair(len(self.picked) - picked, picked)


def corners(box: Box | Detection, width: int, height: int) -> tuple[float, float, float, float]:
    """左上角和右下角，像素。"""
    return box.x1 * width, box.y1 * height, box.x2 * width, box.y2 * height


def is_large(box: Box | Detection, width: int, height: int, min_side: int) -> bool:
    """短边够不够最小边。差一百分之一像素以内也算够：标注只存 6 位小数，正好 80 像素的框读回来可能是 79.9998。"""
    x1, y1, x2, y2 = corners(box, width, height)
    return min(x2 - x1, y2 - y1) >= min_side - 0.01


def check_at(certainties: CertaintyPair, threshold: float) -> CheckResult:
    base, picked = certainties.base, certainties.picked
    return CheckResult(threshold, bisect_right(base, threshold), len(picked) - bisect_right(picked, threshold))


def _short(certainty: float) -> float:
    """往上取到 4 位小数：阈值也只有 4 位，所以和哪个阈值比都和原来一样，文件小一大半。"""
    scale = 10**CLASSIFIER_THRESHOLD_DIGITS
    return math.ceil(certainty * scale) / scale


def _cap(batches: list[list[_Picture]], class_id: int) -> list[list[_Picture]]:
    """这个类别的框太多就均匀地抽掉一些；一个框也不剩的图片不要了。"""
    count = sum(box.class_id == class_id for pictures in batches for picture in pictures for box in picture.boxes)
    if count <= _MAX_BOXES:
        return batches
    chosen = set(random.Random(_SEED).sample(range(count), _MAX_BOXES))
    numbers = iter(range(count))
    capped = []
    for pictures in batches:
        kept = [
            replace(picture, boxes=[box for box in picture.boxes if box.class_id != class_id or next(numbers) in chosen])
            for picture in pictures
        ]
        capped.append([picture for picture in kept if picture.boxes])
    return capped


def training_problem() -> str | None:
    """这个后端训练不了分类器的原因，能训练是 None。只看装没装，不导入：导入 PyTorch 要好几秒。"""
    missing = [package for package in _TRAINING_PACKAGES if importlib.util.find_spec(package) is None]
    if not missing:
        return None
    names = " 和 ".join(_TRAINING_PACKAGES[package] for package in missing)
    return f"后端环境里没有 {names}，训练不了分类器。运行 pip install {' '.join(missing)}，再重启后端；已经训练好的照常能用"


def _load_trainer() -> ModuleType:
    """用到时才导入，见 app.clients.box_trainer。"""
    problem = training_problem()
    if problem is not None:
        raise AppError("TRAINER_UNAVAILABLE", problem)
    try:
        from app.clients import box_trainer
    except (ImportError, OSError) as exc:  # 装了但是坏的，比如缺了动态库
        logger.exception("PyTorch 加载不了")
        raise AppError("TRAINER_UNAVAILABLE", f"PyTorch 加载不了，请重新安装：{exc}") from exc
    return box_trainer


class BoxSorter:
    """自动标注时用的几个分类器。开始标的时候读进来，标到一半改了设置也不影响这一次。不能几个线程同时用。"""

    def __init__(self, loaded: Sequence[tuple[Classifier, BoxModel]]) -> None:
        self._loaded = loaded

    @property
    def classifiers(self) -> list[Classifier]:
        """用的是哪几个。"""
        return [classifier for classifier, _ in self._loaded]

    @property
    def class_ids(self) -> set[int]:
        """它们会把框定成哪些类别。"""
        return {class_id for classifier, _ in self._loaded for class_id in classifier.class_ids}

    @property
    def picked_classes(self) -> list[int]:
        return [classifier.picked_class for classifier, _ in self._loaded]

    def sort(self, image: np.ndarray, found: Sequence[Detection]) -> tuple[list[Detection], Counter[int]]:
        """(重新定过类别的框, 每个「挑出来的类别」挑出了几个)。小的框、别的类别的框不动，置信度都不动。"""
        boxes = list(found)
        if not self._loaded:
            return boxes, Counter()
        height, width = image.shape[:2]
        judged = set()
        for classifier, model in self._loaded:
            chosen = [
                index for index, box in enumerate(boxes)
                if box.class_id in classifier.class_ids and is_large(box, width, height, classifier.min_side)
            ]
            how = classifier.training
            crops = (
                cut(image, corners(boxes[index], width, height), scale=how.crop_scale, size=how.crop_size)
                for index in chosen
            )
            for index, certainty in zip(chosen, model.certainties(crops)):
                if certainty > classifier.threshold:
                    boxes[index] = replace(boxes[index], class_id=classifier.picked_class)
                    judged.add(index)
                else:
                    boxes[index] = replace(boxes[index], class_id=classifier.base_class)
        # 检测模型自己就分这两类时，同一个目标可能有两个框，现在定成了同一类
        kept = strongest(boxes)
        return [boxes[index] for index in kept], Counter(boxes[index].class_id for index in kept if index in judged)


class BoxClassifiers:
    def __init__(
        self, batches: BatchesRepository, images: ImagesRepository, labels: LabelsRepository, classes: ClassesRepository,
        classifiers: ClassifiersRepository, jobs: JobManager, settings: ModelSettings,
    ) -> None:
        self._batches = batches
        self._images = images
        self._labels = labels
        self._classes = classes
        self._classifiers = classifiers
        self._jobs = jobs
        self._settings = settings

    # -- 看、建、改、删 ----------------------------------------------------------------------

    def list(self, project: Project) -> list[ClassifierView]:
        names = self._classes.list(project)
        with project.lock:
            return [self._view(project, classifier, names) for classifier in self._classifiers.list(project)]

    def create(self, project: Project, *, base_class: int, picked_class: int) -> ClassifierView:
        if base_class == picked_class:
            raise AppError("VALIDATION_ERROR", "从哪个类别里挑、挑出来算哪个类别，不能选成同一个")
        with project.lock:
            names = self._classes.list(project)
            if max(base_class, picked_class) >= len(names):
                raise AppError("CLASS_NOT_FOUND", "选的类别不存在，请刷新页面后重选")
            for other in self._classifiers.list(project):
                taken = next((class_id for class_id in (base_class, picked_class) if class_id in other.class_ids), None)
                if taken is not None:
                    raise AppError(
                        "CLASSIFIER_EXISTS",
                        f"「{names[taken]}」已经在分类器「{self._title(other, names)}」里了，一个类别只能放进一个分类器",
                    )
            classifier = Classifier(ClassifierKind.SMALL_CNN, base_class, picked_class, utc_now())
            self._classifiers.save(project, classifier)
            return self._view(project, classifier, names)

    def update(self, project: Project, name: str, *, enabled: bool | None, threshold: float | None) -> ClassifierView:
        with project.lock:
            classifier = self._classifiers.get(project, name)
            classifier = replace(
                classifier,
                enabled=classifier.enabled if enabled is None else enabled,
                threshold=classifier.threshold if threshold is None else threshold,
            )
            self._classifiers.save(project, classifier)
            return self._view(project, classifier, self._classes.list(project))

    def delete(self, project: Project, name: str) -> None:
        with project.lock:
            classifier = self._classifiers.get(project, name)
            self._refuse_training(project, name)
            self._classifiers.delete(project, classifier)

    def forget_class(self, project: Project, class_id: int) -> None:
        """类别被删了，用到它的分类器也没用了。"""
        self._classifiers.forget_class(project, class_id)

    def _refuse_training(self, project: Project, name: str) -> None:
        if any(job.active and job.kind is JobKind.TRAIN and job.target == name for job in self._jobs.list(project.id)):
            raise AppError("CLASSIFIER_BUSY", "这个分类器正在训练，请等它做完，或者先停止")

    def _view(self, project: Project, classifier: Classifier, names: Sequence[str]) -> ClassifierView:
        problem, training = self._problem(project, classifier, names), classifier.training
        if training is None:
            return ClassifierView(classifier, problem, None, [], None)
        certainties = training.val_certainties
        missing = [
            f"「{self._class_name(class_id, names)}」"
            for class_id, found in zip(classifier.class_ids, (certainties.base, certainties.picked)) if not found
        ]
        warning = None if not missing else (
            f"留作检验的图片里没有{'和'.join(missing)}的框，看不出它准不准。"
            "检验用的是每批图片的最后两成，请在那里也标一些，再训练一次"
        )
        return ClassifierView(
            classifier, problem, check_at(certainties, classifier.threshold),
            [check_at(certainties, threshold) for threshold in _TABLE], warning,
        )

    def _problem(self, project: Project, classifier: Classifier, names: Sequence[str]) -> str | None:
        if max(classifier.class_ids) >= len(names):
            return "它分的类别已经不在了，请删掉它重新建"
        if classifier.training is None:
            return "还没有训练"
        if not self._classifiers.has_model(project, classifier):
            return "训练出来的模型文件不见了，请重新训练"
        return None

    @staticmethod
    def _class_name(class_id: int, names: Sequence[str]) -> str:
        return names[class_id] if class_id < len(names) else f"编号 {class_id}"

    def _title(self, classifier: Classifier, names: Sequence[str]) -> str:
        return " / ".join(self._class_name(class_id, names) for class_id in classifier.class_ids)

    # -- 数一数有多少框 ----------------------------------------------------------------------

    def count_boxes(self, project: Project, name: str, min_side: int | None) -> tuple[int, list[BatchBoxes]]:
        """(按多大的最小边数的, 每批各有多少)。只数标好的图片里的。"""
        classifier = self._classifiers.get(project, name)
        classifier = replace(classifier, min_side=min_side or classifier.min_side)
        base, picked = classifier.class_ids
        counts = []
        for record in self._batches.list(project):
            total, large, _ = self._survey(project, record.key, classifier)
            counts.append(BatchBoxes(record.key, BoxPair(total[base], total[picked]), BoxPair(large[base], large[picked])))
        return classifier.min_side, counts

    def _survey(
        self, project: Project, key: str, classifier: Classifier
    ) -> tuple[Counter[int], Counter[int], list[_Picture]]:
        """这批里标好的图片上，这两个类别的框：(各有几个, 其中够大的各有几个, 有够大的框的图片)。

        图片按顺序。只读标注和图片的文件头，不解码。
        """
        states = self._labels.scan(project, key, classes=True)
        wanted = [
            name for name in self._images.list(project, key)
            if name in states and states[name].status is ImageStatus.DONE
            and not set(classifier.class_ids).isdisjoint(states[name].class_ids or ())
        ]
        sizes = self._images.sizes(project, key, set(wanted))
        total: Counter[int] = Counter()
        large: Counter[int] = Counter()
        pictures = []
        for name in wanted:
            annotation = self._labels.read(project, key, name)
            if annotation.status is not ImageStatus.DONE:  # 刚刚被人改了
                continue
            boxes = [box for box in annotation.boxes if box.class_id in classifier.class_ids]
            total.update(box.class_id for box in boxes)
            boxes = [box for box in boxes if name in sizes and is_large(box, *sizes[name], classifier.min_side)]
            large.update(box.class_id for box in boxes)
            if boxes:
                pictures.append(_Picture(key, name, boxes))
        return total, large, pictures

    # -- 训练 --------------------------------------------------------------------------------

    def start_training(
        self, project: Project, name: str, *, keys: Sequence[str] | None, min_side: int | None, flip: bool | None
    ) -> Job:
        """keys：用哪几批，None 是全部。min_side、flip：None 是接着用上一次的。该报的错在这里就报。"""
        classifier = self._classifiers.get(project, name)
        classifier = replace(
            classifier, min_side=min_side or classifier.min_side, flip=classifier.flip if flip is None else flip
        )
        problem = training_problem()
        if problem is not None:
            raise AppError("TRAINER_UNAVAILABLE", problem)
        names = self._classes.list(project)
        if max(classifier.class_ids) >= len(names):
            raise AppError("CLASS_NOT_FOUND", "它分的类别已经不在了，请删掉它重新建")
        wanted = None if keys is None else set(keys)
        for key in wanted or ():
            self._batches.get(project, key)
        # 照进来的先后，不管点的先后：同样的几批，每次训练出来的一样
        chosen = [record.key for record in self._batches.list(project) if wanted is None or record.key in wanted]
        train, val = self._gather(project, classifier, chosen)
        with project.lock:
            self._refuse_training(project, name)
            return self._jobs.submit(Job(
                kind=JobKind.TRAIN, project_id=project.id, title="训练分类器", subject=self._title(classifier, names),
                target=name, work=lambda job: self._train(project, classifier, chosen, job),
                batches=frozenset(chosen), total=len(train) + len(val),
            ))

    def _gather(
        self, project: Project, classifier: Classifier, keys: Sequence[str], check: Callable[[], None] = lambda: None
    ) -> tuple[list[_Picture], list[_Picture]]:
        """(训练用的图片, 留作检验的图片)。框不够就报错，说清楚缺的是哪一类。"""
        names = self._classes.list(project)
        total: Counter[int] = Counter()
        large: Counter[int] = Counter()
        batches = []
        for key in keys:
            check()
            found, found_large, pictures = self._survey(project, key, classifier)
            total += found
            large += found_large
            batches.append(pictures)
        shortages = [
            f"「{self._class_name(class_id, names)}」标好的框一共 {total[class_id]} 个，"
            f"其中短边不小于 {classifier.min_side} 像素的 {large[class_id]} 个，至少要 {MIN_BOXES} 个"
            for class_id in classifier.class_ids if large[class_id] < MIN_BOXES
        ]
        if shortages:
            raise AppError("TOO_FEW_BOXES", "；".join(shortages) + "。请多标一些，或者把最小边调小再训练")
        for class_id in classifier.class_ids:
            batches = _cap(batches, class_id)
        if sum(map(len, batches)) < 2:
            raise AppError("TOO_FEW_BOXES", "够大的框都在同一张图片上。训练和检验要用不同的图片，请再标一张")
        train, val = split_images(batches, SplitMode.TAIL, _VAL_RATIO)
        counts = Counter(box.class_id for picture in train for box in picture.boxes)
        self._check_train(classifier, names, BoxPair(counts[classifier.base_class], counts[classifier.picked_class]))
        return train, val

    def _check_train(self, classifier: Classifier, names: Sequence[str], boxes: BoxPair) -> None:
        for class_id, count in zip(classifier.class_ids, (boxes.base, boxes.picked)):
            if count < _MIN_TRAIN_BOXES:
                raise AppError(
                    "TOO_FEW_BOXES",
                    f"每批图片的最后两成留作检验，剩下能拿来训练的图片里，「{self._class_name(class_id, names)}」只有 "
                    f"{count} 个够大的框，至少要 {_MIN_TRAIN_BOXES} 个。请在每批靠前的图片里也标一些",
                )

    def _train(self, project: Project, classifier: Classifier, keys: Sequence[str], job: Job) -> str:
        job.note = "正在加载 PyTorch"
        trainer = _load_trainer()
        job.clean_up = trainer.release_memory  # 停了、出错了也一样要还
        train, val = self._gather(project, classifier, keys, job.check)  # 排队的时候可能又标了一些
        job.total = len(train) + len(val)
        job.note = "正在取小图"
        train_crops, val_crops = (self._cut(project, classifier, pictures, job) for pictures in (train, val))
        names = self._classes.list(project)
        self._check_train(classifier, names, train_crops.boxes)  # 有的图片可能读不出来
        device = trainer.pick_device(use_gpu=self._settings.use_gpu, device_id=self._settings.device_id)
        job.done, job.total = 0, trainer.EPOCHS
        job.note = f"用 {'CPU' if device == 'cpu' else 'GPU'} 训练"

        def count_epoch() -> None:
            job.done += 1

        model = trainer.train(
            train_crops.pixels, train_crops.picked, flip=classifier.flip, device=device,
            check=job.check, on_epoch=count_epoch,
        )
        job.note = "正在检验"
        # 拿导出来的文件，走自动标注时走的那条路：量的就是以后用的
        certainties = list(zip(BoxModel(model).certainties(val_crops.pixels), val_crops.picked))
        training = Training(
            trained_at=utc_now(), crop_scale=CROP_SCALE, crop_size=CROP_SIZE,
            train_images=train_crops.images, val_images=val_crops.images, train_boxes=train_crops.boxes,
            val_certainties=CertaintyPair(
                base=sorted(_short(certainty) for certainty, picked in certainties if not picked),
                picked=sorted(_short(certainty) for certainty, picked in certainties if picked),
            ),
        )
        with project.lock:
            now = self._classifiers.get(project, classifier.name)  # 训练的时候可能改过阈值和开关，照现在的留着
            trained = self._classifiers.save_trained(
                project, replace(now, min_side=classifier.min_side, flip=classifier.flip, training=training), model
            )
            view = self._view(project, trained, names)
        return self._summary(view, names)

    def _cut(self, project: Project, classifier: Classifier, pictures: Sequence[_Picture], job: Job) -> _Crops:
        pixels = np.empty((sum(len(picture.boxes) for picture in pictures), CROP_SIZE, CROP_SIZE, 3), np.uint8)
        picked: list[bool] = []
        images = 0
        for picture in pictures:
            job.check()
            image = self._images.read(project, picture.batch, picture.name)
            if image is None:
                logger.warning("%s/%s 不在了或者坏了，跳过", picture.batch, picture.name)
            else:
                images += 1
                height, width = image.shape[:2]
                for box in picture.boxes:
                    pixels[len(picked)] = cut(image, corners(box, width, height), scale=CROP_SCALE, size=CROP_SIZE)
                    picked.append(box.class_id == classifier.picked_class)
            job.done += 1
        return _Crops(images, pixels[: len(picked)], np.array(picked, dtype=bool))

    def _summary(self, view: ClassifierView, names: Sequence[str]) -> str:
        training = view.classifier.training
        base, picked = (self._class_name(class_id, names) for class_id in view.classifier.class_ids)
        text = f"用 {training.train_boxes.base} 个「{base}」、{training.train_boxes.picked} 个「{picked}」训练好了"
        if view.warning is not None:
            return f"{text}。{view.warning}"
        checked = "，".join(
            f"「{name}」{right} / {total}（{right / total:.1%}）" for name, right, total in (
                (base, view.current.base_right, len(training.val_certainties.base)),
                (picked, view.current.picked_right, len(training.val_certainties.picked)),
            )
        )
        return f"{text}。拿没训练过的框检验，阈值 {view.current.threshold:g} 时认对{checked}"

    # -- 用 ----------------------------------------------------------------------------------

    def sorter(self, project: Project, class_ids: set[int]) -> BoxSorter:
        """开着、能用、而且和这次要标的类别有关的那些。class_ids：检测模型会标出哪些类别。"""
        names = self._classes.list(project)
        with project.lock:
            return BoxSorter([
                (classifier, self._load(project, classifier, names)) for classifier in self._classifiers.list(project)
                if classifier.enabled and not class_ids.isdisjoint(classifier.class_ids)
                and self._problem(project, classifier, names) is None
            ])

    def _load(self, project: Project, classifier: Classifier, names: Sequence[str]) -> BoxModel:
        try:
            return BoxModel(self._classifiers.read_model(project, classifier))
        except ValueError as exc:
            raise AppError(
                "CLASSIFIER_UNUSABLE",
                f"分类器「{self._title(classifier, names)}」的模型文件坏了，请重新训练它，或者先把它关掉",
            ) from exc

    def pack(self, project: Project, name: str) -> bytes:
        """给别的程序用的 zip：模型和一份说明。怎么用写在 README 里。"""
        with project.lock:
            classifier = self._classifiers.get(project, name)
            names = self._classes.list(project)
            problem = self._problem(project, classifier, names)
            if problem is not None:
                raise AppError("CLASSIFIER_UNUSABLE", f"没有可以下载的：{problem}")
            model = self._classifiers.read_model(project, classifier)
        about = {
            "format": "label_yolo.box_classifier",
            "version": 1,
            "kind": classifier.kind,
            "base_class": names[classifier.base_class],
            "picked_class": names[classifier.picked_class],
            "picked_output": 1,
            "threshold": classifier.threshold,
            "min_side": classifier.min_side,
            "crop_scale": classifier.training.crop_scale,
            "input_size": classifier.training.crop_size,
            "input_color": "BGR",
            "input_range": [0, 255],
        }
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("model.onnx", model)
            archive.writestr("model.json", json.dumps(about, ensure_ascii=False, indent=2) + "\n")
        return output.getvalue()
