"""分类器的文件，都在 classifiers/ 里。

    <原来的类别>-<挑出来的类别>.json         设置，和上一次训练的情况
    <原来的类别>-<挑出来的类别>_<序号>.onnx  训练出来的模型，用的是哪一个写在上面那个文件里

文件名里是两个类别的编号，和标注里存的一样，所以类别改名不影响它。
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated

from pydantic import Field, TypeAdapter

from app.core.constants import (
    CLASSIFIER_MIN_SIDE,
    CLASSIFIER_MIN_SIDE_MAX,
    CLASSIFIER_MIN_SIDE_MIN,
    CLASSIFIER_THRESHOLD,
)
from app.core.enums import ClassifierKind
from app.core.errors import AppError
from app.repositories.files import atomic_write, read_file, remove_file
from app.repositories.projects import Project

logger = logging.getLogger("classifiers")

# 0-1.json 和 0-1_3.onnx：两个类别的编号，模型还有序号
_FILE = re.compile(r"([0-9]{1,9})-([0-9]{1,9})(?:\.json|_([0-9]{1,9})\.onnx)")

ClassId = Annotated[int, Field(ge=0)]


@dataclass(frozen=True, slots=True)
class BoxPair:
    """两个类别各有几个框。"""

    base: int
    picked: int


@dataclass(frozen=True, slots=True)
class CertaintyPair:
    """两个类别的框，模型各有多大把握说它是「挑出来的类别」，从小到大。"""

    base: list[float]
    picked: list[float]


@dataclass(frozen=True, slots=True)
class Training:
    """上一次训练的情况。"""

    trained_at: str
    crop_scale: float  # 小图是怎么取的，见 app.clients.box_classifier：用的时候要和训练时一样
    crop_size: int
    train_images: int
    val_images: int
    train_boxes: BoxPair
    # 留作检验的框。每个都存着，换成哪个阈值都能算出认对几个，不用重新训练
    val_certainties: CertaintyPair


@dataclass(frozen=True, slots=True)
class Classifier:
    kind: ClassifierKind
    base_class: ClassId  # 原来的类别
    picked_class: ClassId  # 从里面挑出来的类别
    created_at: str
    enabled: bool = True  # 自动标注时用它
    threshold: Annotated[float, Field(ge=0, le=1)] = CLASSIFIER_THRESHOLD  # 把握大于它才算挑出来的类别
    # 短边不到这么多像素的框不训练，也不判
    min_side: Annotated[int, Field(ge=CLASSIFIER_MIN_SIDE_MIN, le=CLASSIFIER_MIN_SIDE_MAX)] = CLASSIFIER_MIN_SIDE
    flip: bool = True  # 训练时把小图随机左右翻
    model_file: str | None = None  # 训练出来的模型；还没训练时，它和下面这个都是 None
    training: Training | None = None

    @property
    def name(self) -> str:
        return f"{self.base_class}-{self.picked_class}"

    @property
    def class_ids(self) -> tuple[int, int]:
        return self.base_class, self.picked_class


_FORMAT = TypeAdapter(Classifier)


class ClassifiersRepository:
    """换模型时要换两个文件，所以改、读模型都要拿着 project.lock，不然可能正好碰上换到一半。"""

    def list(self, project: Project) -> list[Classifier]:
        """先建的在前。读不懂的跳过并写进日志，同样的两个类别再建一次就换掉它。"""
        found = []
        for path in project.classifiers_dir.glob("*.json"):
            if not _FILE.fullmatch(path.name):
                continue
            try:
                found.append(self._load(path))
            except FileNotFoundError:  # 列目录之后被删掉了
                pass
            except ValueError as exc:
                logger.warning("跳过读不懂的分类器 %s：%s", path, exc)
        return sorted(found, key=lambda item: (item.created_at, item.class_ids))

    def get(self, project: Project, name: str) -> Classifier:
        found = next((item for item in self.list(project) if item.name == name), None)  # 只认已经有的，名字不会变成路径
        if found is None:
            raise AppError("CLASSIFIER_NOT_FOUND", "没有这个分类器，可能已被删除")
        return found

    def save(self, project: Project, classifier: Classifier) -> None:
        # 一项一行：检验的那几千个数不会占掉几千行，别的一眼就能看到
        items = _FORMAT.dump_python(classifier, mode="json").items()
        lines = [f"  {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}" for key, value in items]
        text = "{\n" + ",\n".join(lines) + "\n}\n"
        atomic_write(project.classifiers_dir / f"{classifier.name}.json", text.encode("utf-8"), durable=True)

    def save_trained(self, project: Project, classifier: Classifier, model: bytes) -> Classifier:
        """连同新训练出来的模型一起存，返回存下来的样子。

        新模型先写好，再换设置，最后才删旧模型：停在哪一步，设置里写的那个模型都在。
        """
        old = self._models(project, classifier.name)
        file = f"{classifier.name}_{max(old, default=0) + 1}.onnx"
        atomic_write(project.classifiers_dir / file, model, durable=True)
        classifier = replace(classifier, model_file=file)
        self.save(project, classifier)
        self._remove(old.values())
        return classifier

    def has_model(self, project: Project, classifier: Classifier) -> bool:
        return classifier.model_file is not None and (project.classifiers_dir / classifier.model_file).is_file()

    def read_model(self, project: Project, classifier: Classifier) -> bytes:
        return read_file(project.classifiers_dir / str(classifier.model_file))

    def delete(self, project: Project, classifier: Classifier) -> None:
        remove_file(project.classifiers_dir / f"{classifier.name}.json")
        self._remove(self._models(project, classifier.name).values())

    def forget_class(self, project: Project, class_id: int) -> None:
        """删掉用到这个类别的，连读不懂的也删：以后新加的类别会用到同一个编号。"""
        for path in list(project.classifiers_dir.glob("*")):
            match = _FILE.fullmatch(path.name)
            if match and class_id in (int(match[1]), int(match[2])):
                remove_file(path)

    @staticmethod
    def _load(path: Path) -> Classifier:
        classifier = _FORMAT.validate_json(read_file(path))
        if classifier.name != path.stem:
            raise ValueError("里面写的类别和文件名对不上")
        if (classifier.model_file is None) != (classifier.training is None):
            raise ValueError("训练的情况和模型文件只写了一样")
        if classifier.model_file is not None:
            match = _FILE.fullmatch(classifier.model_file)  # 会拿它拼成路径
            if not match or not match[3]:
                raise ValueError("里面写的模型文件名不对")
        return classifier

    @staticmethod
    def _models(project: Project, name: str) -> dict[int, Path]:
        """序号 -> 这个分类器的模型文件。平时只有一个，多出来的是换到一半停了留下的。"""
        matches = ((path, _FILE.fullmatch(path.name)) for path in project.classifiers_dir.glob(f"{name}_*.onnx"))
        return {int(match[3]): path for path, match in matches if match}

    @staticmethod
    def _remove(paths: Iterable[Path]) -> None:
        for path in paths:
            try:
                remove_file(path)
            except OSError as exc:  # 留着也只占一点地方，下次训练会再删
                logger.warning("旧模型 %s 没删掉：%s", path, exc)
