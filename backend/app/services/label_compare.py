"""标注质检的比对：一张图的标注和模型找到的框差在哪儿，按模型的改会变成什么样，又怎么改回去。都是纯函数。"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from app.core.enums import LabelDifference
from app.repositories.label_checks import Difference, UnjudgedPair
from app.repositories.labels import Box
from app.services.box_classifiers import is_large

# 同一类的两个框重叠不到阈值，但至少有这么多：还是同一个目标，只是没对齐。再少就当成两个目标，一个漏标、一个多标
_TOUCHING = 0.2
# 每条边都差不到这么多，就是同一个框（4K 的图上不到半个像素）：标注存的是中心和宽高、6 位小数，读回来末位会差一点
_SAME_PLACE = 1e-4

# (标注的框, 模型的框) -> 算不算同一类
SameClass = Callable[[Box, Box], bool]


def overlap(a: Box, b: Box) -> float:
    """两个框的 IoU：重叠的部分占合起来的多少。"""
    width = min(a.x2, b.x2) - max(a.x1, b.x1)
    height = min(a.y2, b.y2) - max(a.y1, b.y1)
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / ((a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - shared)


def class_rule(size: tuple[int, int], pairs: Sequence[UnjudgedPair]) -> SameClass:
    """这张图上，两个框算不算同一类。size：图片的 (宽, 高)。

    分类器不判小框，人标的时候也不用费心分：两个框只要有一个不够大，它分的两个类别就当成同一类。
    """
    def same(label: Box, found: Box) -> bool:
        return label.class_id == found.class_id or any(
            {label.class_id, found.class_id} == {pair.base, pair.picked}
            and not all(is_large(box, *size, pair.min_side) for box in (label, found))
            for pair in pairs
        )

    return same


def compare(
    labels: Sequence[Box], found: Sequence[Box], *, iou: float,
    same_class: SameClass = lambda label, box: label.class_id == box.class_id, unknown: Sequence[Box] = (),
) -> list[Difference]:
    """标注和模型找到的框对不上的地方，全对上时是空的。

    一个框最多配一次，重叠多的先配：先配同一类、重叠够 iou 的，这是一致；再配重叠够 iou、类别不同的；再配同一类、有重叠但
    不够 iou 的，这是没对齐。剩下的模型的框是漏标，剩下的标注的框是多标。

    unknown：模型标不出来的类别的标注框，不拿来比。剩下的模型的框要是压在它们上面，说的是同一个目标，不算漏标。
    """
    overlaps = sorted(
        ((overlap(label, box), row, column) for row, label in enumerate(labels) for column, box in enumerate(found)),
        key=lambda item: (-item[0], item[1], item[2]),
    )
    free_labels, free_found = set(range(len(labels))), set(range(len(found)))
    differences: list[Difference] = []

    def pair_up(enough: float, kind: LabelDifference | None, *, same: bool) -> None:
        for value, row, column in overlaps:
            if value < enough:
                return
            if row in free_labels and column in free_found and same_class(labels[row], found[column]) == same:
                free_labels.discard(row)
                free_found.discard(column)
                if kind is not None:
                    differences.append(Difference(kind, labels[row], found[column], round(value, 4)))

    pair_up(iou, None, same=True)
    pair_up(iou, LabelDifference.CLASS, same=False)
    pair_up(_TOUCHING, LabelDifference.SHIFTED, same=True)
    differences += [
        Difference(LabelDifference.MISSING, None, found[column]) for column in sorted(free_found)
        if not any(overlap(found[column], box) >= iou for box in unknown)
    ]
    differences += [Difference(LabelDifference.EXTRA, labels[row], None) for row in sorted(free_labels)]
    return differences


def weight(difference: Difference) -> float:
    """这一处差多少，0～1：模型越有把握、两个框差得越远，越值得先看。"""
    if difference.kind is LabelDifference.EXTRA:
        return 1.0
    if difference.kind is LabelDifference.SHIFTED:
        return 1.0 - difference.iou
    return difference.found.confidence


def involves(difference: Difference, class_id: int) -> bool:
    """标注的框或者模型的框是这一类。"""
    return any(box is not None and box.class_id == class_id for box in (difference.label, difference.found))


def same_box(a: Box, b: Box) -> bool:
    """同一类、同一个位置，不看置信度。"""
    return a.class_id == b.class_id and all(
        abs(ours - theirs) < _SAME_PLACE
        for ours, theirs in zip((a.x1, a.y1, a.x2, a.y2), (b.x1, b.y1, b.x2, b.y2))
    )


def same_difference(a: Difference, b: Difference) -> bool:
    """说的是同一处。"""
    def same(ours: Box | None, theirs: Box | None) -> bool:
        return ours is theirs if ours is None or theirs is None else same_box(ours, theirs)

    return a.kind is b.kind and same(a.label, b.label) and same(a.found, b.found)


# -- 改标注 ------------------------------------------------------------------------------------


def place_of(boxes: Sequence[Box], wanted: Box) -> int | None:
    return next((index for index, box in enumerate(boxes) if same_box(box, wanted)), None)


def _changed(difference: Difference) -> Box:
    """按模型的改了以后，这一处是哪个框；多标的改了以后没有框。写进标注的框没有置信度。"""
    label, found = difference.label, difference.found
    if difference.kind is LabelDifference.CLASS:  # 只改类别，位置不动
        return Box(found.class_id, label.x1, label.y1, label.x2, label.y2)
    class_id = found.class_id if label is None else label.class_id  # 没对齐的只换位置，类别不动
    return Box(class_id, found.x1, found.y1, found.x2, found.y2)


def apply_difference(boxes: Sequence[Box], difference: Difference) -> list[Box] | None:
    """按模型的改这一处：漏标的加上模型的框，多标的删掉，类别不同的只改类别，没对齐的换成模型的框。

    标注里已经找不到这一处说的那个框了（后来在别处改过）是 None。
    """
    if difference.kind is LabelDifference.MISSING:
        added = _changed(difference)
        return list(boxes) if place_of(boxes, added) is not None else [*boxes, added]
    at = place_of(boxes, difference.label)
    if at is None:
        return None
    changed = [] if difference.kind is LabelDifference.EXTRA else [_changed(difference)]
    return [*boxes[:at], *changed, *boxes[at + 1 :]]


def revert_difference(boxes: Sequence[Box], difference: Difference) -> list[Box] | None:
    """把改过的这一处改回去。找不到当时改成的那个框了（后来又在别处改过）是 None。删掉的框放回最后。"""
    if difference.kind is LabelDifference.EXTRA:
        return list(boxes) if place_of(boxes, difference.label) is not None else [*boxes, difference.label]
    at = place_of(boxes, _changed(difference))
    if at is None:
        return None
    original = [] if difference.label is None else [difference.label]
    return [*boxes[:at], *original, *boxes[at + 1 :]]
