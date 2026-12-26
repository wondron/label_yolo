"""auto_label.json：自动标注选的模型、置信度和类别对应。整批标和一张张标用的都是它。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Annotated

from pydantic import Field, TypeAdapter

from app.core.constants import CONFIDENCE_MAX, CONFIDENCE_MIN
from app.repositories.files import atomic_write, read_file
from app.repositories.projects import Project

logger = logging.getLogger("auto_label")


@dataclass(frozen=True, slots=True)
class AutoLabelChoices:
    model: str | None  # 模型名；还没选过是 None
    confidence: Annotated[float, Field(ge=CONFIDENCE_MIN, le=CONFIDENCE_MAX)]
    # 模型的类别名 -> 项目里的类别编号；None 是不要，没写的是没选过
    class_map: dict[str, Annotated[int, Field(ge=0)] | None] = field(default_factory=dict)


_FORMAT = TypeAdapter(AutoLabelChoices)


class ChoicesRepository:
    def load(self, project: Project) -> AutoLabelChoices | None:
        """没有或者坏了都是 None：它只是省得用户再选一遍。"""
        try:
            return _FORMAT.validate_json(read_file(project.auto_label_file))
        except FileNotFoundError:
            return None
        except ValueError as exc:
            logger.warning("%s 读不出来，当作没选过：%s", project.auto_label_file, exc)
            return None

    def save(self, project: Project, choices: AutoLabelChoices) -> None:
        atomic_write(project.auto_label_file, _FORMAT.dump_json(choices, indent=2) + b"\n")
