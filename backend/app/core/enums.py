from __future__ import annotations

from enum import StrEnum


class ImageStatus(StrEnum):
    """一张图片标到哪一步。"""

    PENDING = "pending"  # 还没标
    SUGGESTED = "suggested"  # 模型标的，等人确认
    DONE = "done"  # 标好了；一个框也没有就是负样本
    SKIPPED = "skipped"  # 跳过，不进数据集


class BatchKind(StrEnum):
    """一批图片是怎么来的。"""

    IMAGES = "images"  # 在页面上传的图片
    VIDEO = "video"  # 从视频抽的帧
    FOLDER = "folder"  # 从本机文件夹导入的


class JobKind(StrEnum):
    EXTRACT = "extract"  # 视频抽帧
    FOLDER = "folder"  # 从文件夹导入
    AUTO_LABEL = "auto_label"  # 用模型标注
    TRAIN = "train"  # 训练分类器
    LABEL_CHECK = "label_check"  # 标注质检：用模型查标好的图片
    EXPORT = "export"  # 导出数据集


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    FINISHED = "finished"
    CANCELLED = "cancelled"
    FAILED = "failed"


class ClassifierKind(StrEnum):
    """分类器是用什么方法做的。"""

    SMALL_CNN = "small_cnn"  # 小卷积模型


class LabelDifference(StrEnum):
    """标注质检：标注和模型对不上的一处是哪一种。"""

    MISSING = "missing"  # 漏标：模型找到了，标注里没有
    EXTRA = "extra"  # 多标：标注里有，模型没找到
    CLASS = "class"  # 类别不同：位置对得上，类别不一样
    SHIFTED = "shifted"  # 没对齐：同一类，有重叠，但是差得多


class FixAction(StrEnum):
    """标注质检：对一处差异做什么。"""

    APPLY = "apply"  # 按模型的改标注
    KEEP = "keep"  # 标注没错，不改
    UNDO = "undo"  # 撤销上面两种


class FixState(StrEnum):
    """标注质检：一处差异处理到哪一步。"""

    OPEN = "open"  # 还没处理
    APPLIED = "applied"  # 按模型的改了
    KEPT = "kept"  # 看过了，不改


class SplitMode(StrEnum):
    """训练集和验证集怎么分。"""

    TAIL = "tail"  # 每批按顺序取最后一段做验证：适合视频，相邻的帧不会分到两边
    BATCH = "batch"  # 整批整批地分：最能看出对新场景的效果
    RANDOM = "random"  # 随机抽


class UnknownClasses(StrEnum):
    """导入的标注里有项目没有的类别时怎么办。"""

    ADD = "add"  # 加到项目里
    DROP = "drop"  # 不要这些框
