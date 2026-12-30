"""标注质检：用模型把标好的图片再跑一遍，找出和标注对不上的。检查本身一个标注文件都不动；人说按模型改才改，撤销以后一个字节不差。"""

import contextlib
import json
import shutil
import threading
import unittest
from collections.abc import Iterator, Sequence
from unittest import mock

import cv2
import numpy as np

from app.clients.detector import OnnxDetector
from app.core.enums import ClassifierKind, LabelDifference
from app.repositories.classifiers import BoxPair, CertaintyPair, Classifier, ClassifiersRepository, Training
from app.repositories.label_checks import CheckedImage, CheckRecord, Difference, Entry, LabelChecksRepository, UnjudgedPair
from app.repositories.labels import Box
from app.services.label_check import count
from app.services.label_compare import (
    apply_difference,
    class_rule,
    compare,
    involves,
    overlap,
    revert_difference,
    weight,
)
from tests.onnx_models import GRID, blue_classifier, save_grid_model
from tests.support import AppCase, box

MISSING, EXTRA, CLASS, SHIFTED = LabelDifference


def found(class_id: int, x1: float, y1: float, x2: float, y2: float, confidence: float = 0.9) -> Box:
    """模型的框；标注的框直接写 Box。"""
    return Box(class_id, x1, y1, x2, y2, confidence)


class CompareTest(unittest.TestCase):
    A = (0.1, 0.1, 0.3, 0.3)
    B = (0.6, 0.6, 0.9, 0.9)

    def kinds(self, labels, boxes, iou=0.5, **more) -> list[LabelDifference]:
        return [difference.kind for difference in compare(labels, boxes, iou=iou, **more)]

    def test_how_much_two_boxes_share(self):
        whole = Box(0, 0.0, 0.0, 0.4, 0.4)
        self.assertEqual(overlap(whole, whole), 1.0)
        self.assertEqual(overlap(whole, Box(0, 0.4, 0.0, 0.8, 0.4)), 0.0)  # 只挨着边
        self.assertEqual(overlap(whole, Box(0, 0.6, 0.6, 0.9, 0.9)), 0.0)
        self.assertAlmostEqual(overlap(whole, Box(0, 0.2, 0.0, 0.6, 0.4)), 1 / 3)  # 各有一半重叠
        self.assertAlmostEqual(overlap(whole, Box(0, 0.1, 0.1, 0.3, 0.3)), 0.25)  # 套在里面的小框
        self.assertAlmostEqual(overlap(Box(0, 0.1, 0.1, 0.3, 0.3), whole), 0.25)

    def test_what_the_model_agrees_with_is_no_difference(self):
        self.assertEqual(self.kinds([], []), [])
        self.assertEqual(self.kinds([Box(0, *self.A), Box(1, *self.B)], [found(1, *self.B), found(0, *self.A)]), [])
        self.assertEqual(self.kinds([Box(0, *self.A)], [found(0, 0.12, 0.1, 0.32, 0.3)]), [])  # 没完全对齐，够阈值就行

    def test_what_only_the_model_found(self):
        lone = found(1, *self.B, 0.7)
        self.assertEqual(compare([Box(0, *self.A)], [found(0, *self.A), lone], iou=0.5), [Difference(MISSING, None, lone)])
        self.assertEqual(compare([], [lone], iou=0.5), [Difference(MISSING, None, lone)])  # 负样本

    def test_what_the_model_did_not_find(self):
        lone = Box(1, *self.B)
        self.assertEqual(compare([Box(0, *self.A), lone], [found(0, *self.A)], iou=0.5), [Difference(EXTRA, lone, None)])
        self.assertEqual(compare([lone], [], iou=0.5), [Difference(EXTRA, lone, None)])

    def test_the_same_place_under_another_class(self):
        ours, theirs = Box(0, *self.A), found(1, *self.A, 0.8)
        self.assertEqual(compare([ours], [theirs], iou=0.5), [Difference(CLASS, ours, theirs, 1.0)])

    def test_the_same_class_not_lined_up(self):
        ours = Box(0, 0.1, 0.1, 0.5, 0.5)
        near = found(0, 0.3, 0.1, 0.7, 0.5)  # 重叠三分之一：还是同一个目标
        far = found(0, 0.45, 0.1, 0.85, 0.5)  # 重叠十五分之一：当成两个目标
        [difference] = compare([ours], [near], iou=0.5)
        self.assertEqual((difference.kind, difference.label, difference.found), (SHIFTED, ours, near))
        self.assertAlmostEqual(difference.iou, 1 / 3, places=3)
        self.assertEqual(self.kinds([ours], [far]), [MISSING, EXTRA])
        self.assertEqual(self.kinds([ours], [near], iou=0.3), [])  # 阈值放低，算对上了
        self.assertEqual(self.kinds([ours], [found(1, 0.3, 0.1, 0.7, 0.5)]), [MISSING, EXTRA])  # 类别也不同：两个目标

    def test_each_box_is_paired_once_and_the_closest_first(self):
        first, second = Box(0, 0.1, 0.1, 0.5, 0.5), Box(0, 0.14, 0.1, 0.54, 0.5)
        near_second = found(0, 0.15, 0.1, 0.55, 0.5)
        self.assertEqual(compare([first, second], [near_second], iou=0.5), [Difference(EXTRA, first, None)])
        spare = found(0, 0.1, 0.1, 0.52, 0.5, 0.4)  # 模型的两个框都压着同一个标注：一个配上，一个是多出来的
        self.assertEqual(
            compare([first], [found(0, 0.1, 0.1, 0.5, 0.5), spare], iou=0.5), [Difference(MISSING, None, spare)]
        )

    def test_the_same_class_is_paired_before_another_class(self):
        """同一处模型给了两个类别：和标注同类的算对上，另一个是标注里没有的，哪怕它重叠得更多。"""
        ours = Box(0, 0.1, 0.1, 0.5, 0.5)
        same, other = found(0, 0.1, 0.1, 0.5, 0.42, 0.6), found(1, 0.1, 0.1, 0.5, 0.5, 0.9)
        self.assertEqual(compare([ours], [other, same], iou=0.5), [Difference(MISSING, None, other)])

    def test_the_kinds_come_in_one_order(self):
        labels = [Box(0, 0.0, 0.0, 0.2, 0.2), Box(0, 0.3, 0.0, 0.5, 0.2), Box(1, 0.6, 0.0, 0.8, 0.2)]
        boxes = [found(0, 0.9, 0.9, 1.0, 1.0), found(0, 0.38, 0.0, 0.58, 0.2), found(0, 0.6, 0.0, 0.8, 0.2)]
        self.assertEqual(self.kinds(labels, boxes), [CLASS, SHIFTED, MISSING, EXTRA])

    def test_how_much_a_difference_weighs(self):
        ours = Box(0, *self.A)
        self.assertEqual(weight(Difference(EXTRA, ours, None)), 1.0)
        self.assertEqual(weight(Difference(MISSING, None, found(0, *self.A, 0.7))), 0.7)
        self.assertEqual(weight(Difference(CLASS, ours, found(1, *self.A, 0.4), 0.9)), 0.4)
        self.assertAlmostEqual(weight(Difference(SHIFTED, ours, found(0, *self.A), 0.3)), 0.7)

    def test_which_classes_a_difference_is_about(self):
        difference = Difference(CLASS, Box(0, *self.A), found(2, *self.A), 1.0)
        self.assertEqual([involves(difference, class_id) for class_id in (0, 1, 2)], [True, False, True])
        self.assertFalse(involves(Difference(EXTRA, Box(0, *self.A), None), 1))


class UnknownClassTest(unittest.TestCase):
    """D3a：模型标不出来的类别不比；压在这种标注框上的模型的框，说的是同一个目标，也不算漏标。"""

    HEAD = (0.1, 0.1, 0.5, 0.5)

    def missing(self, *boxes: Box, unknown=(Box(7, *HEAD),), labels=()) -> list[Box]:
        differences = compare(labels, boxes, iou=0.5, unknown=unknown)
        self.assertEqual({difference.kind for difference in differences} - {MISSING}, set())
        return [difference.found for difference in differences]

    def test_what_lies_on_it_is_not_missing(self):
        on_it, touching = found(0, 0.12, 0.1, 0.52, 0.5), found(0, 0.35, 0.1, 0.75, 0.5)  # 重叠 0.9 和 0.23
        elsewhere = found(0, 0.6, 0.6, 0.9, 0.9)
        self.assertEqual(self.missing(on_it, touching, elsewhere), [touching, elsewhere])
        self.assertEqual(self.missing(on_it, unknown=()), [on_it])

    def test_other_labels_are_paired_first(self):
        """同一处又标了一个会比的框：先和它配上，不受影响。"""
        on_it, twin = found(0, *self.HEAD), found(0, 0.1, 0.1, 0.5, 0.48, 0.6)
        self.assertEqual(self.missing(on_it, labels=(Box(0, *self.HEAD),)), [])
        self.assertEqual(self.missing(on_it, twin, labels=(Box(0, *self.HEAD),)), [])
        # 类别不同的照样说得出来，不会因为下面压着一个不比的就不报
        [difference] = compare([Box(1, *self.HEAD)], [on_it], iou=0.5, unknown=[Box(7, *self.HEAD)])
        self.assertEqual(difference.kind, CLASS)


class SmallBoxTest(unittest.TestCase):
    """D3b：分类器不判小框，这种大小的框，它分的两个类别当成同一类。"""

    SIZE = (200, 100)  # 宽、高不一样：短边要按像素算

    def kinds(self, label: Box, box: Box, min_side: int = 40) -> list[LabelDifference]:
        rule = class_rule(self.SIZE, [UnjudgedPair(1, 2, min_side)])
        return [difference.kind for difference in compare([label], [box], iou=0.5, same_class=rule)]

    def test_small_boxes_are_not_told_apart(self):
        small, large = (0.1, 0.1, 0.4, 0.49), (0.1, 0.1, 0.4, 0.5)  # 60 x 39 和 60 x 40 像素
        self.assertEqual(self.kinds(Box(1, *small), found(2, *small)), [])
        self.assertEqual(self.kinds(Box(2, *small), found(1, *small)), [])
        self.assertEqual(self.kinds(Box(1, *large), found(2, *large)), [CLASS])
        self.assertEqual(self.kinds(Box(1, *small), found(2, *small), min_side=39), [CLASS])

    def test_one_of_the_two_is_small(self):
        """模型的框没判过，或者人那边不用费心分：都不说类别不同。"""
        small, large = (0.1, 0.1, 0.4, 0.49), (0.1, 0.1, 0.4, 0.5)
        self.assertEqual(self.kinds(Box(1, *large), found(2, *small)), [])
        self.assertEqual(self.kinds(Box(1, *small), found(2, *large)), [])

    def test_other_classes_stay_different(self):
        small = (0.1, 0.1, 0.2, 0.2)
        self.assertEqual(self.kinds(Box(0, *small), found(1, *small)), [CLASS])
        self.assertEqual(self.kinds(Box(2, *small), found(3, *small)), [CLASS])

    def test_not_lined_up_keeps_the_class_of_the_label(self):
        """小框没对齐：换位置，人定的类别不动。"""
        ours, theirs = Box(2, 0.1, 0.1, 0.3, 0.4), found(1, 0.2, 0.1, 0.4, 0.4)
        [difference] = compare([ours], [theirs], iou=0.5, same_class=class_rule(self.SIZE, [UnjudgedPair(1, 2, 40)]))
        self.assertEqual(difference.kind, SHIFTED)
        self.assertEqual(apply_difference([ours], difference), [Box(2, 0.2, 0.1, 0.4, 0.4)])


class ChangeTest(unittest.TestCase):
    """按模型的改一处，再改回去。"""

    POT, SPOON = Box(0, 0.1, 0.2, 0.5, 0.6), Box(1, 0.6, 0.6, 0.9, 0.9)
    LID = Box(0, 0.7, 0.0, 0.95, 0.2)

    def test_there_and_back(self):
        boxes = [self.POT, self.LID, self.SPOON]
        for difference, changed in (
            (Difference(MISSING, None, found(1, 0.0, 0.7, 0.2, 0.9)), [*boxes, Box(1, 0.0, 0.7, 0.2, 0.9)]),
            (Difference(EXTRA, self.SPOON, None), [self.POT, self.LID]),
            (
                Difference(CLASS, self.LID, found(1, 0.7, 0.01, 0.95, 0.2), 0.9),
                [self.POT, Box(1, 0.7, 0.0, 0.95, 0.2), self.SPOON],
            ),
            (
                Difference(SHIFTED, self.POT, found(0, 0.3, 0.2, 0.7, 0.6), 0.3),
                [Box(0, 0.3, 0.2, 0.7, 0.6), self.LID, self.SPOON],
            ),
        ):
            with self.subTest(difference.kind):
                self.assertEqual(apply_difference(boxes, difference), changed)
                self.assertEqual(revert_difference(changed, difference), boxes)

    def test_the_box_is_not_there_any_more(self):
        """后来在别处改过了：不猜，交给调用的人去说。"""
        wrong = Difference(CLASS, self.POT, found(1, 0.1, 0.2, 0.5, 0.6), 1.0)
        for difference in (wrong, Difference(EXTRA, self.POT, None)):
            self.assertIsNone(apply_difference([self.SPOON], difference))
        self.assertIsNone(revert_difference([self.SPOON], wrong))
        self.assertIsNone(revert_difference([self.SPOON], Difference(MISSING, None, found(0, 0.1, 0.2, 0.5, 0.6))))

    def test_already_the_way_the_model_says(self):
        """标注存的是 6 位小数，读回来差一点点：不会加出两个一样的框。"""
        near = Box(0, 0.1000004, 0.2, 0.5, 0.5999996)
        self.assertEqual(apply_difference([near], Difference(MISSING, None, found(0, 0.1, 0.2, 0.5, 0.6))), [near])
        self.assertEqual(revert_difference([self.POT], Difference(EXTRA, self.POT, None)), [self.POT])


PERSON, HEAD, BLUE = 0, 1, 2  # 小模型认得的三类；项目里只有前两类
LABELS = ("人", "人头")


def cell(number: int) -> dict[str, float]:
    """第几格（0～3，从左到右、从上到下）里，模型的框在哪儿。"""
    (x1, x2), (y1, y2) = GRID[number % 2], GRID[number // 2]
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2}


def label(class_id: int, number: int, **moved: float) -> dict:
    """标在第几格的框；moved：哪条边挪到哪儿。"""
    return box(class_id, **(cell(number) | moved))


def grid(*cells: tuple[float, ...] | None, side: int = 160, tag: int = 0) -> bytes:
    """一张图，四格各是什么：(哪一类, 模型有多大把握)，或者直接写 (红, 绿, 蓝)；None 是黑的，模型找不到东西。tag 让内容不一样。"""
    pixels = np.zeros((side, side, 3), np.uint8)
    half = side // 2
    for number, what in enumerate(cells):
        if what is None:
            continue
        colour = what if len(what) == 3 else [what[1] if channel == what[0] else 0 for channel in range(3)]
        top, left = number // 2 * half, number % 2 * half
        pixels[top : top + half, left : left + half] = [round(value * 255) for value in reversed(colour)]
    pixels[0, 0] = tag % 256, tag // 256, 0
    return cv2.imencode(".png", pixels)[1].tobytes()


class CountTest(unittest.TestCase):
    """接着上次数到的往下数，和从头数一样。"""

    def image(self, name: str, *kinds: tuple[LabelDifference, int]) -> CheckedImage:
        found = tuple(
            Difference(kind, *((None, Box(class_id, 0, 0, 1, 1, 0.9)) if kind is LabelDifference.MISSING else (Box(class_id, 0, 0, 1, 1), None)))
            for kind, class_id in kinds
        )
        return CheckedImage("一批", name, (64, 48), "v", "v", None, 1.0, (), found, [Entry(n, item) for n, item in enumerate(found)], len(found))

    def numbers(self, record: CheckRecord) -> tuple:
        numbers = count(record)
        kinds = {kind.value: number for kind, number in numbers.kinds.items() if number}
        return numbers.open, kinds, {class_id: sum(found.values()) for class_id, found in numbers.classes.items()}

    def test_only_what_is_new_is_added(self):
        missing, extra = LabelDifference.MISSING, LabelDifference.EXTRA
        record = CheckRecord("模型", 0.25, 0.5, ("一批",), 3, labels={0: 4, 2: 1})
        self.assertEqual(self.numbers(record), (0, {}, {0: 0, 2: 0}))
        record.images.append(self.image("a", (missing, 0), (extra, 0), (extra, 1)))
        for _ in range(2):  # 没有新的，再数一遍还是这么多
            self.assertEqual(self.numbers(record), (1, {"missing": 1, "extra": 2}, {0: 2, 1: 1, 2: 0}))
        record.images.append(self.image("b", (missing, 1)))
        self.assertEqual(self.numbers(record), (2, {"missing": 2, "extra": 2}, {0: 2, 1: 2, 2: 0}))
        record.images = [record.images[1]]  # 删了类别，换了一份：从头数
        self.assertEqual(self.numbers(record), (1, {"missing": 1}, {0: 0, 1: 1, 2: 0}))


class CheckCase(AppCase):
    """一批「照片」，和四格的小模型。"""

    def setUp(self):
        super().setUp()
        self.tag = 0
        self.key = self.batch()
        self.add_model()

    def add_model(self, names: Sequence[str] = (*LABELS, "蓝"), *, name: str = "best") -> None:
        data = save_grid_model(self.temp / "m.onnx", dict(enumerate(names))).read_bytes()
        self.ok(self.client.post(f"{self.url}/models", params={"name": f"{name}.onnx"}, content=data), 201)

    def add(
        self, cells: Sequence, labels: Sequence[dict] | None, *, status: str = "done", key: str | None = None,
        side: int = 160,
    ) -> str:
        """加一张图，标好；labels 是 None 就不标。返回图片名。"""
        self.tag += 1
        data = grid(*cells, side=side, tag=self.tag)
        name = self.ok(self.upload(key or self.key, f"p{self.tag}.png", data), 201)["name"]
        if labels is not None:
            self.ok(self.save(key or self.key, name, list(labels), status))
        return name

    def begin(self, **changes):
        body = {"model": "best", "confidence": 0.3, "iou": 0.5, "batches": [self.key]} | changes
        return self.client.post(f"{self.url}/label-check", json=body)

    def check(self, **changes) -> dict:
        """检查完，返回汇总。"""
        self.finish(self.ok(self.begin(**changes), 202))
        return self.latest()

    def latest(self) -> dict | None:
        return self.ok(self.client.get(f"{self.url}/label-check"))["check"]

    def listed(self, **params) -> dict:
        return self.ok(self.client.get(f"{self.url}/label-check/images", params=params))

    def names(self, **params) -> list[str]:
        return [image["name"] for image in self.listed(**params)["images"]]

    def image(self, name: str) -> dict:
        return next(image for image in self.listed()["images"] if image["name"] == name)

    @contextlib.contextmanager
    def held(self, at: int = 1) -> Iterator[threading.Event]:
        """模型算到第 at 张时停住，给出的事件就是到了那里；出了这个 with 再接着算。"""
        real, calls, reached, gate = OnnxDetector.detect, [], threading.Event(), threading.Event()

        def detect(detector, *args):
            calls.append(1)
            if len(calls) == at:
                reached.set()
                gate.wait(20)
            return real(detector, *args)

        with mock.patch.object(OnnxDetector, "detect", detect):
            try:
                yield reached
            finally:
                gate.set()

    @staticmethod
    def states(image: dict) -> list[tuple[int, str, str]]:
        return [(item["id"], item["kind"], item["state"]) for item in image["differences"]]

    def label_files(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted((self.root / "labels").glob("*/*"))}


class CheckTest(CheckCase):
    def test_nothing_checked_yet(self):
        self.assertIsNone(self.latest())
        self.assertEqual(self.listed(), {"check": None, "total": 0, "offset": 0, "open": 0, "images": []})

    def test_what_the_model_agrees_with_is_not_listed(self):
        self.add([(PERSON, 0.9), None, None, (HEAD, 0.8)], [label(HEAD, 3), label(PERSON, 0)])
        self.add([None, (HEAD, 0.6), None, None], [label(HEAD, 1)])
        self.add([None] * 4, [])  # 负样本，模型也什么都没找到
        job = self.ok(self.begin(), 202)
        self.assertEqual((job["kind"], job["title"], job["subject"]), ("label_check", "标注质检", "best"))
        self.assertEqual(job["batches"], [self.key])
        self.assertEqual(self.finish(job), "比了 3 张，标注和模型全都对得上")
        check = self.latest()
        self.assertEqual(
            [check[key] for key in ("status", "model", "confidence", "iou", "device", "batches", "error")],
            ["finished", "best", 0.3, 0.5, "CPU", [self.key], None],
        )
        numbers = ("total", "done", "compared", "unreadable", "differing", "open")
        self.assertEqual([check[key] for key in numbers], [3, 3, 3, 0, 0, 0])
        self.assertEqual(check["counts"], {"missing": 0, "extra": 0, "class": 0, "shifted": 0})
        nothing = {"missing": 0, "extra": 0, "wrong": 0, "shifted": 0}
        self.assertEqual(check["classes"], [{"class_id": 0, "labels": 1} | nothing, {"class_id": 1, "labels": 2} | nothing])
        self.assertEqual(check["skipped"], [])
        self.assertIsNotNone(check["finished_at"])
        self.assertEqual(self.listed()["images"], [])

    def test_what_differs_is_listed_worst_first(self):
        low = self.add([None, None, (PERSON, 0.6), None], [])  # 漏标一个
        wrong = self.add([(HEAD, 0.6), (HEAD, 0.8), None, None], [label(PERSON, 0)])  # 类别不同，还漏标一个
        extra = self.add([(PERSON, 0.9), None, None, None], [label(PERSON, 0), label(HEAD, 3)])  # 多标一个
        self.assertEqual(self.finish(self.ok(self.begin(), 202)), "比了 3 张，3 张和模型对不上，一共 4 处")
        check = self.latest()
        self.assertEqual((check["differing"], check["open"]), (3, 3))
        self.assertEqual(check["counts"], {"missing": 2, "extra": 1, "class": 1, "shifted": 0})
        self.assertEqual(check["classes"], [
            {"class_id": 0, "labels": 2, "missing": 1, "extra": 0, "wrong": 1, "shifted": 0},
            {"class_id": 1, "labels": 1, "missing": 1, "extra": 1, "wrong": 0, "shifted": 0},
        ])
        listed = self.listed()
        self.assertEqual((listed["check"], listed["total"], listed["open"]), (check["id"], 3, 3))
        self.assertEqual(
            [(image["name"], image["batch"], image["score"], image["changed"], image["gone"]) for image in listed["images"]],
            [(wrong, self.key, 1.4, False, False), (extra, self.key, 1.0, False, False), (low, self.key, 0.6, False, False)],
        )
        self.assertEqual([(image["width"], image["height"]) for image in listed["images"]], [(160, 160)] * 3)
        first, second, third = (image["differences"] for image in listed["images"])
        self.assertEqual(first, [
            {"id": 0, "state": "open", "kind": "class", "iou": 1.0,
             "label": label(PERSON, 0) | {"confidence": None}, "found": label(HEAD, 0) | {"confidence": 0.6}},
            {"id": 1, "state": "open", "kind": "missing", "iou": None,
             "label": None, "found": label(HEAD, 1) | {"confidence": 0.8}},
        ])
        self.assertEqual(
            [(item["kind"], item["label"]["class_id"], item["found"]) for item in second], [("extra", HEAD, None)]
        )
        self.assertEqual([(item["kind"], item["label"]) for item in third], [("missing", None)])

    def test_boxes_not_lined_up(self):
        self.add([(PERSON, 0.9), None, None, None], [label(PERSON, 0, x1=0.25, x2=0.625)])  # 只重叠三分之一
        self.assertEqual(self.check()["counts"]["shifted"], 1)
        [image] = self.listed()["images"]
        self.assertEqual((image["differences"][0]["iou"], image["score"]), (0.3333, 0.6667))
        self.assertEqual(self.check(iou=0.3)["differing"], 0)  # 阈值放低，算对上了

    def test_the_model_must_be_sure_enough(self):
        self.add([(PERSON, 0.4), None, None, None], [])
        self.assertEqual(self.check(confidence=0.5)["differing"], 0)
        self.assertEqual(self.check(confidence=0.3)["counts"]["missing"], 1)

    def test_only_what_a_person_finished_is_compared(self):
        seen = [(PERSON, 0.9), None, None, None]
        self.add(seen, None)
        self.add(seen, [], status="skipped")
        self.add(seen, [label(PERSON, 0, confidence=0.9)], status="suggested")
        self.assertIn("没有标好的", self.fails(self.begin(), 422, "NOTHING_TO_CHECK"))
        name = self.add(seen, [])
        other = self.batch("另一批")
        self.add(seen, [], key=other)
        check = self.check()
        self.assertEqual((check["total"], check["compared"]), (1, 1))
        self.assertEqual(self.names(), [name])

    def test_the_labels_are_left_as_they_are(self):
        self.add([(HEAD, 0.9), None, None, None], [label(PERSON, 0)])
        self.add([(HEAD, 0.9), None, None, None], [])
        self.add([(HEAD, 0.9), None, None, None], [], status="skipped")
        before = self.label_files()
        self.assertEqual(self.check()["differing"], 2)
        self.listed()
        self.assertEqual(self.label_files(), before)

    def test_what_cannot_be_read_is_passed_over(self):
        broken = self.add([(PERSON, 0.9), None, None, None], [label(PERSON, 0)])
        gone = self.add([(PERSON, 0.9), None, None, None], [label(PERSON, 0)])
        self.add([(PERSON, 0.9), None, None, None], [])
        (self.root / "labels" / self.key / f"{broken}.txt").write_text("看不懂\n", "utf-8")
        (self.root / "images" / self.key / f"{gone}.png").write_bytes(b"not an image")
        self.assertEqual(self.finish(self.ok(self.begin(), 202)), "比了 1 张，1 张和模型对不上，一共 1 处；另有 2 张读不出来，没有比")
        check = self.latest()
        self.assertEqual((check["total"], check["done"], check["compared"], check["unreadable"]), (3, 3, 1, 2))


class ChangedSinceTest(CheckCase):
    """检查以后标注在别处改了：拿模型当时找到的框重新比，不用再跑模型。"""

    SEEN = [(PERSON, 0.9), None, None, None]

    def setUp(self):
        super().setUp()
        self.first = self.add(self.SEEN, [label(PERSON, 0), label(HEAD, 1), label(HEAD, 2)])  # 多标两个
        self.second = self.add(self.SEEN, [label(HEAD, 3)])  # 漏标一个，多标一个
        self.assertEqual(self.check()["open"], 2)
        patcher = mock.patch.object(OnnxDetector, "detect", side_effect=AssertionError("又跑了一遍模型"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def now(self, name: str) -> tuple[bool, bool, list[tuple[int, str, str]]]:
        image = self.image(name)
        return image["changed"], image["gone"], self.states(image)

    def test_what_is_still_different(self):
        self.assertEqual(self.now(self.first), (False, False, [(0, "extra", "open"), (1, "extra", "open")]))
        self.ok(self.save(self.key, self.first, [label(PERSON, 0), label(HEAD, 2)]))  # 在标注页删掉一个
        self.ok(self.save(self.key, self.second, [label(HEAD, 3)]))  # 原样又存了一遍
        self.assertEqual(self.now(self.first), (True, False, [(1, "extra", "open")]))  # 还差着的，编号不变
        self.assertEqual(self.now(self.second), (False, False, [(0, "missing", "open"), (1, "extra", "open")]))
        self.ok(self.save(self.key, self.first, [label(PERSON, 0), label(HEAD, 2), label(HEAD, 3)]))  # 又多画一个
        self.assertEqual(self.now(self.first), (True, False, [(1, "extra", "open"), (2, "extra", "open")]))

    def test_what_is_fixed_elsewhere_counts_as_done(self):
        """改好了的图片还在列表里原来的位置，写着已经对得上；汇总还是检查时的。"""
        self.ok(self.save(self.key, self.first, [label(PERSON, 0)]))
        listed = self.listed()
        self.assertEqual(([image["name"] for image in listed["images"]], listed["open"]), ([self.first, self.second], 1))
        self.assertEqual(self.now(self.first), (True, False, []))
        check = self.latest()
        self.assertEqual((check["open"], check["differing"], check["counts"]["extra"]), (1, 2, 3))
        self.assertEqual(self.names(open_only=True), [self.second])
        # 不用翻到它那一页，剩几张没处理也是对的
        self.ok(self.save(self.key, self.second, [label(PERSON, 0)]))
        self.assertEqual(self.listed(limit=1)["open"], 0)

    def test_no_longer_a_finished_image(self):
        path = self.root / "labels" / self.key / f"{self.first}.txt"
        for what, change, back in (
            ("跳过了", lambda: self.ok(self.save(self.key, self.first, [label(PERSON, 0)], "skipped")), None),
            ("改成没标的", lambda: self.ok(self.save(self.key, self.first, [], "pending")), None),
            ("标注被改坏了", lambda: path.write_text("看不懂\n", "utf-8"), path.unlink),
        ):
            with self.subTest(what):
                change()
                self.assertEqual(self.now(self.first), (True, True, []))
                self.assertEqual(self.listed()["open"], 1)
                if back is not None:
                    back()
                self.ok(self.save(self.key, self.first, [label(PERSON, 0), label(HEAD, 1), label(HEAD, 2)]))
                self.assertEqual(self.now(self.first), (False, False, [(0, "extra", "open"), (1, "extra", "open")]))  # 又能处理了

    def test_deleted_images(self):
        body = {"images": [{"batch": self.key, "name": self.first}]}
        self.ok(self.client.post(f"{self.url}/images/delete", json=body))
        self.assertEqual(self.now(self.first), (True, True, []))
        self.ok(self.client.delete(f"{self.url}/batches/{self.key}"), 204)
        listed = self.listed()
        self.assertEqual(([image["gone"] for image in listed["images"]], listed["open"]), ([True, True], 0))

    def test_images_moved_to_another_batch(self):
        """挪到另一批去了，还是同一张图，标注也还是那些：接着能处理。"""
        to = self.batch("另一批")
        body = {"images": [{"batch": self.key, "name": self.first}], "to": to}
        self.ok(self.client.post(f"{self.url}/images/move", json=body))
        self.assertEqual([(image["name"], image["batch"], image["gone"]) for image in self.listed()["images"]],
                         [(self.first, to, False), (self.second, self.key, False)])
        self.assertEqual(self.names(batch=to), [self.first])
        self.ok(self.save(to, self.first, [label(PERSON, 0)]))  # 在新的那一批里改
        self.assertEqual(self.now(self.first), (True, False, []))


class FixCase(CheckCase):
    """检查好了三张：类别不同加没对齐、多标、漏标，按差得多少排。"""

    def setUp(self):
        super().setUp()
        self.shifted = label(HEAD, 3, x1=0.375, x2=0.75)  # 和模型的框重叠三分之一
        self.wrong = self.add([(HEAD, 0.9), None, None, (HEAD, 0.8)], [label(PERSON, 0), self.shifted])
        self.extra = self.add([(PERSON, 0.9), None, None, None], [label(PERSON, 0), label(HEAD, 1)])
        self.missing = self.add([None, None, (PERSON, 0.7), None], [])
        check = self.check()
        self.assertEqual(check["counts"], {"missing": 1, "extra": 1, "class": 1, "shifted": 1})
        self.assertEqual(self.names(), [self.wrong, self.extra, self.missing])
        self.before = self.label_files()

    def act(self, name: str, action: str, ids: list[int] | None = None, /, **changes):
        body = {"check": self.latest()["id"], "action": action, "differences": ids} | changes
        return self.client.post(f"{self.url}/label-check/images/{name}", json=body)

    def done(self, name: str, action: str, ids: list[int] | None = None) -> dict:
        body = self.ok(self.act(name, action, ids))
        self.assertEqual(body["image"]["name"], name)
        return body

    def boxes(self, name: str) -> list[dict]:
        found = self.annotation(self.key, name)
        self.assertEqual(found["status"], "done")
        return [
            {key: value if key == "class_id" else round(value, 6) for key, value in item.items() if key != "confidence"}
            for item in found["boxes"]
        ]


class FixTest(FixCase):
    def test_the_labels_changed_as_the_model_says(self):
        body = self.done(self.wrong, "apply")  # 这张图里的每一处
        # 类别不同的只改类别，没对齐的只换位置
        self.assertEqual(self.boxes(self.wrong), [label(HEAD, 0), label(HEAD, 3)])
        self.assertEqual(self.states(body["image"]), [(0, "class", "applied"), (1, "shifted", "applied")])
        self.assertEqual((body["image"]["changed"], body["image"]["gone"], body["check"]["open"]), (True, False, 2))
        body = self.done(self.missing, "apply", [0])
        self.assertEqual(self.boxes(self.missing), [label(PERSON, 2)])
        self.assertEqual(body["listed"], {
            "batch": self.key, "name": self.missing, "status": "done", "has_boxes": True, "class_ids": [PERSON],
        })
        body = self.done(self.extra, "apply")
        self.assertEqual(self.boxes(self.extra), [label(PERSON, 0)])
        self.assertEqual((self.states(body["image"]), body["check"]["open"]), ([(0, "extra", "applied")], 0))
        for content in self.label_files().values():  # 没有置信度那一列，训练能直接读
            self.assertTrue(all(len(line.split()) == 5 for line in content.splitlines()))
        # 处理过的还在原来的位置，汇总也还是检查时的
        listed = self.listed()
        self.assertEqual([image["name"] for image in listed["images"]], [self.wrong, self.extra, self.missing])
        self.assertEqual({state for image in listed["images"] for _, _, state in self.states(image)}, {"applied"})
        self.assertEqual(self.latest()["counts"], {"missing": 1, "extra": 1, "class": 1, "shifted": 1})
        self.assertEqual(self.names(open_only=True), [])
        self.assertEqual(self.check()["differing"], 0)  # 用同一个模型再检查一遍，全对上了

    def test_one_at_a_time(self):
        body = self.done(self.wrong, "apply", [1])
        self.assertEqual(self.states(body["image"]), [(0, "class", "open"), (1, "shifted", "applied")])
        self.assertEqual(self.boxes(self.wrong), [label(PERSON, 0), label(HEAD, 3)])
        self.assertEqual(body["check"]["open"], 3)  # 这张图还有一处
        body = self.done(self.wrong, "apply", [0])
        self.assertEqual((body["check"]["open"], self.boxes(self.wrong)), (2, [label(HEAD, 0), label(HEAD, 3)]))

    def test_undone(self):
        for name in (self.wrong, self.extra, self.missing):
            self.done(name, "apply")
        self.assertTrue(all(content != self.before[file] for file, content in self.label_files().items()))
        body = self.done(self.wrong, "undo", [0])
        self.assertEqual(self.states(body["image"]), [(0, "class", "open"), (1, "shifted", "applied")])
        self.assertEqual(self.boxes(self.wrong), [label(PERSON, 0), label(HEAD, 3)])
        for name in (self.wrong, self.extra, self.missing):
            body = self.done(name, "undo")
            self.assertFalse(body["image"]["changed"])
        self.assertEqual((body["check"]["open"], self.label_files()), (3, self.before))
        states = [[state for _, _, state in self.states(image)] for image in self.listed()["images"]]
        self.assertEqual(states, [["open", "open"], ["open"], ["open"]])

    def test_undone_the_file_is_the_same_to_the_last_byte(self):
        """别的工具写的标注：几位小数、有没有空行、谁在前谁在后，撤销以后都不变，不管按什么先后撤销。"""
        path = self.root / "labels" / self.key / f"{self.extra}.txt"
        content = (
            b"\xef\xbb\xbf1 0.75 0.25 .375 0.375\r\n\r\n0 0.25 0.25 0.375 0.375\r\n"
            b"1 0.75 0.75 0.375 0.3750\n1 0.1000005 0.85 0.200001 0.1"
        )
        path.write_bytes(content)
        self.check()
        self.assertEqual([state[1] for state in self.states(self.image(self.extra))], ["extra"] * 3)
        for order in ([0, 1, 2], [2, 1, 0], [1, 0, 2], None):
            with self.subTest(order=order):
                for number in (0, 1, 2):
                    self.done(self.extra, "apply", [number])
                self.assertEqual(path.read_bytes(), b"0 0.250000 0.250000 0.375000 0.375000\n")
                for number in order or ():
                    self.done(self.extra, "undo", [number])
                if order is None:
                    self.done(self.extra, "undo")
                self.assertEqual(path.read_bytes(), content)
                self.assertFalse(self.image(self.extra)["changed"])

    def test_kept_as_it_is(self):
        body = self.done(self.wrong, "keep", [0])
        self.assertEqual(self.states(body["image"]), [(0, "class", "kept"), (1, "shifted", "open")])
        self.assertEqual(body["check"]["open"], 3)
        body = self.done(self.wrong, "keep")
        self.assertEqual((body["image"]["changed"], body["check"]["open"], self.label_files()), (False, 2, self.before))
        self.assertEqual(self.names(open_only=True), [self.extra, self.missing])
        # 说过不改的，标注在别处改了、它还差着：还是不改
        self.ok(self.save(self.key, self.wrong, [label(PERSON, 0), self.shifted, label(HEAD, 1)]))
        self.assertEqual(
            self.states(self.image(self.wrong)), [(0, "class", "kept"), (1, "shifted", "kept"), (2, "extra", "open")]
        )
        body = self.done(self.wrong, "undo", [1])
        self.assertEqual(self.states(body["image"]), [(0, "class", "kept"), (1, "shifted", "open"), (2, "extra", "open")])

    def test_kept_and_applied_are_undone_together(self):
        self.done(self.wrong, "keep", [0])
        self.done(self.wrong, "apply", [1])
        body = self.done(self.wrong, "undo")
        self.assertEqual(self.states(body["image"]), [(0, "class", "open"), (1, "shifted", "open")])
        self.assertEqual(self.label_files(), self.before)

    def test_changed_here_and_then_elsewhere(self):
        self.done(self.missing, "apply")  # 加上了模型的框
        self.ok(self.save(self.key, self.missing, []))  # 在标注页又删掉了：又差着了
        self.assertEqual(self.states(self.image(self.missing)), [(0, "missing", "open")])
        self.done(self.missing, "apply")
        nudged = label(PERSON, 2, x2=0.45)  # 在标注页把它挪了一点点：还对得上，可是撤销不了了
        self.ok(self.save(self.key, self.missing, [nudged]))
        self.assertEqual(self.states(self.image(self.missing)), [(0, "missing", "applied")])
        self.assertIn("「标注」页", self.fails(self.act(self.missing, "undo"), 409, "CHECK_CONFLICT"))
        self.assertEqual(self.boxes(self.missing), [nudged])

    def test_what_was_added_elsewhere_stays_after_undoing(self):
        self.done(self.extra, "apply")
        self.ok(self.save(self.key, self.extra, [label(PERSON, 0), label(HEAD, 3)]))  # 在标注页又画了一个
        self.done(self.extra, "undo", [0])
        self.assertCountEqual(self.boxes(self.extra), [label(PERSON, 0), label(HEAD, 3), label(HEAD, 1)])

    def test_what_cannot_be_done_changes_nothing(self):
        self.fails(self.act("没有这张", "apply"), 404, "CHECK_NOT_FOUND")
        self.fails(self.act(self.wrong, "apply", [7]), 409, "CHECK_CONFLICT")  # 没有这一处
        self.fails(self.act(self.wrong, "undo", [0]), 409, "CHECK_CONFLICT")  # 还没处理过
        for wrong in (
            {"action": "delete"}, {"differences": []}, {"differences": [-1]}, {"check": None}, {"action": None},
        ):
            self.fails(self.act(self.wrong, "apply", **wrong), 422, "VALIDATION_ERROR")
        self.assertEqual(self.label_files(), self.before)
        self.done(self.wrong, "apply", [0])
        changed = self.label_files()
        self.fails(self.act(self.wrong, "apply", [0, 1]), 409, "CHECK_CONFLICT")  # 有一处处理过了：另一处也不动
        self.assertEqual(self.label_files(), changed)
        self.ok(self.save(self.key, self.extra, [label(PERSON, 0)], "skipped"))
        self.assertIn("不是标好的", self.fails(self.act(self.extra, "apply"), 409, "CHECK_CONFLICT"))

    def test_two_people_at_the_same_difference(self):
        """两个人看着同一处：先到的算，后到的什么也没改，还收到一句说得清的话。"""
        mine = {"check": self.latest()["id"], "differences": [0]}
        self.ok(self.act(self.extra, "keep", **mine))
        said = self.fails(self.act(self.extra, "apply", **mine), 409, "CHECK_CONFLICT")
        self.assertIn("刚刚有人处理过", said)
        self.assertEqual(self.label_files(), self.before)
        self.assertEqual(self.states(self.image(self.extra)), [(0, "extra", "kept")])

    def test_two_requests_at_once(self):
        """真的同时到：只有一个成。"""
        body = {"check": self.latest()["id"], "action": "apply", "differences": [0]}
        url, together, codes = f"{self.url}/label-check/images/{self.missing}", threading.Barrier(4), []

        def send() -> None:
            together.wait(10)
            codes.append(self.client.post(url, json=body).status_code)

        threads = [threading.Thread(target=send) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        self.assertEqual(sorted(codes), [200, 409, 409, 409])
        self.assertEqual(self.boxes(self.missing), [label(PERSON, 2)])

    def test_the_label_changed_elsewhere_meanwhile(self):
        """页面上还显示着旧的那一处，标注在别处改了：说的那一处不在了，什么都不改；重新比出来的是新的一处。"""
        self.ok(self.save(self.key, self.extra, [label(PERSON, 0), label(HEAD, 1, x2=0.9)]))
        before = self.label_files()
        self.fails(self.act(self.extra, "apply", [0]), 409, "CHECK_CONFLICT")
        self.assertEqual(self.label_files(), before)
        self.assertEqual(self.states(self.image(self.extra)), [(1, "extra", "open")])
        self.done(self.extra, "apply", [1])
        self.assertEqual(self.boxes(self.extra), [label(PERSON, 0)])

    def test_results_of_an_earlier_check(self):
        """别人刚刚重新检查过，这个页面上还是旧的：编号可能对到别的一处上去，所以不动。"""
        old = self.latest()["id"]
        self.check()
        self.assertIn("重新检查过", self.fails(self.act(self.wrong, "apply", check=old), 409, "CHECK_CONFLICT"))
        self.assertEqual(self.label_files(), self.before)


class FilterTest(FixCase):
    def setUp(self):
        super().setUp()
        self.other = self.batch("另一批")
        self.both = self.add([(PERSON, 0.5), None, None, None], [label(HEAD, 3)], key=self.other)  # 漏标一个人，多标一个人头
        order = [batch["key"] for batch in self.ok(self.client.get(f"{self.url}/batches"))["batches"]]
        for asked in ([self.other, self.key], [self.key, self.other, self.key]):  # 点的先后、点了两遍都不算
            self.assertEqual(self.check(batches=asked)["batches"], order)

    def test_by_kind(self):
        # 分数：没对齐加类别不同 1.57，漏标加多标 1.5，多标 1，漏标 0.7
        self.assertEqual(self.names(), [self.wrong, self.both, self.extra, self.missing])
        self.assertEqual(self.names(kind="extra"), [self.both, self.extra])
        self.assertEqual(self.names(kind="missing"), [self.both, self.missing])
        self.assertEqual(self.names(kind="class"), [self.wrong])
        self.assertEqual(self.names(kind="shifted"), [self.wrong])
        self.fails(self.client.get(f"{self.url}/label-check/images", params={"kind": "别的"}), 422, "VALIDATION_ERROR")

    def test_by_class(self):
        self.assertEqual(self.names(class_id=PERSON), [self.wrong, self.both, self.missing])  # 标注的、模型的框是它都算
        self.assertEqual(self.names(class_id=HEAD), [self.wrong, self.both, self.extra])
        self.assertEqual(self.names(class_id=7), [])

    def test_a_kind_and_a_class_are_about_one_difference(self):
        """这张图漏标的是人、多标的是人头：「漏标的人头」「多标的人」里都没有它。"""
        self.assertEqual(self.names(kind="missing", class_id=PERSON), [self.both, self.missing])
        self.assertEqual(self.names(kind="missing", class_id=HEAD), [])
        self.assertEqual(self.names(kind="extra", class_id=PERSON), [])

    def test_by_batch(self):
        self.assertEqual(self.names(batch=self.other), [self.both])
        self.assertEqual(self.names(batch=self.key, kind="extra"), [self.extra])
        self.assertEqual(self.names(batch="没有这一批"), [])

    def test_only_what_is_left(self):
        self.done(self.wrong, "apply", [0])
        self.done(self.extra, "keep")
        self.assertEqual(self.names(open_only=True), [self.wrong, self.both, self.missing])
        # 种类、类别要落在没处理的那一处上
        self.assertEqual(self.names(open_only=True, kind="class"), [])
        self.assertEqual(self.names(open_only=True, kind="shifted"), [self.wrong])
        self.assertEqual(self.names(open_only=True, class_id=PERSON), [self.both, self.missing])
        self.assertEqual(self.names(kind="class"), [self.wrong])  # 不只看没处理的：处理过的也在

    def test_page_by_page(self):
        first, rest = self.listed(limit=3), self.listed(limit=3, offset=3)
        self.assertEqual([image["name"] for image in first["images"]], [self.wrong, self.both, self.extra])
        self.assertEqual([image["name"] for image in rest["images"]], [self.missing])
        self.assertEqual([(page["total"], page["offset"]) for page in (first, rest)], [(4, 0), (4, 3)])
        self.assertEqual(self.listed(offset=10)["images"], [])


class ClassesTest(CheckCase):
    """比的是「现在让模型标这张图会标成什么」：检测模型、类别对应，再加上开着的分类器。"""

    def map_classes(self, class_map: dict[str, int | None], model: str = "best") -> None:
        body = {"model": model, "confidence": 0.5, "class_map": class_map}
        self.ok(self.client.put(f"{self.url}/auto-label", json=body), 204)

    def test_matched_by_name_or_as_chosen_for_auto_labelling(self):
        self.add_model(["person", "人头", "蓝"], name="other")
        self.add([(PERSON, 0.9), None, None, (HEAD, 0.9)], [label(PERSON, 0), label(HEAD, 3)])
        check = self.check(model="other")  # 只有人头同名
        self.assertEqual((check["compared"], check["differing"]), (1, 0))
        self.assertEqual(check["skipped"], [{"class_id": PERSON, "boxes": 1}])
        self.map_classes({"person": PERSON}, "other")
        check = self.check(model="other")
        self.assertEqual((check["skipped"], check["differing"]), ([], 0))
        self.assertEqual([item["labels"] for item in check["classes"]], [1, 1])
        self.map_classes({"person": PERSON, "人头": None}, "other")  # 同名的也可以不要
        self.assertEqual(self.check(model="other")["skipped"], [{"class_id": HEAD, "boxes": 1}])

    def test_the_choice_of_model_for_auto_labelling_stays(self):
        self.map_classes({"人": PERSON})
        self.add_model(name="other")
        self.add([None] * 4, [])
        before = (self.root / "auto_label.json").read_bytes()
        self.check(model="other", confidence=0.7)
        self.assertEqual((self.root / "auto_label.json").read_bytes(), before)

    def test_classes_the_model_cannot_label_are_left_out(self):
        """模型不认识的类别：它们的框不会一个个都算成多标。"""
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["帽子"]}), 201)
        name = self.add([(PERSON, 0.9), None, None, None], [label(PERSON, 0), label(2, 3), label(2, 1)])
        self.add([None] * 4, [label(2, 0)])
        check = self.check()
        self.assertEqual((check["differing"], check["skipped"]), (0, [{"class_id": 2, "boxes": 3}]))
        self.assertEqual([(item["class_id"], item["labels"]) for item in check["classes"]], [(PERSON, 1)])
        self.assertEqual(self.names(), [])
        self.assertEqual(len(self.annotation(self.key, name)["boxes"]), 3)

    def test_what_lies_on_a_label_left_out_is_not_missing(self):
        """D3a：项目分「人头」「帽子」，模型只会标「人头」。标成「帽子」的不比，模型在同一处找到的「人头」也不算漏标。"""
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["帽子"]}), 201)
        seen = [(HEAD, 0.9), (HEAD, 0.8), None, None]
        name = self.add(seen, [label(2, 0)])  # 第 0 格压着，第 1 格没有
        self.add([(HEAD, 0.9), None, None, None], [label(2, 0, x1=0.09)])
        self.assertEqual(self.check()["differing"], 1)
        [image] = self.listed()["images"]
        self.assertEqual((image["name"], [item["found"]["x1"] for item in image["differences"]]), (name, [cell(1)["x1"]]))
        # 标注改过以后重新比，用的也是这条规矩
        self.ok(self.save(self.key, name, [label(2, 0), label(2, 1)]))
        self.assertEqual(self.image(name)["differences"], [])
        self.ok(self.save(self.key, name, [label(2, 1)]))
        self.assertEqual(len(self.image(name)["differences"]), 1)

    def test_nothing_in_common(self):
        self.add_model(["猫", "狗", "鸟"], name="cats")
        self.add([(PERSON, 0.9), None, None, None], [])
        ended = self.wait(self.ok(self.begin(model="cats"), 202))
        self.assertEqual(ended["status"], "failed")
        self.assertIn("「自动标注」页", ended["error"])
        self.assertIsNone(self.latest())

    def test_a_class_deleted_afterwards(self):
        """以后新加的类别会用到同一个编号：结果里不能还留着旧的，不然会标成新加的那一类。"""
        self.add([(PERSON, 0.9), (HEAD, 0.8), None, None], [])
        self.add([(HEAD, 0.8), None, None, None], [])
        self.assertEqual(self.check()["counts"]["missing"], 3)
        self.ok(self.client.delete(f"{self.url}/classes/{HEAD}"))
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["帽子"]}), 201)
        for _ in range(2):
            check, listed = self.latest(), self.listed()["images"]
            self.assertEqual((check["counts"]["missing"], check["differing"]), (1, 1))
            self.assertEqual([item["class_id"] for item in check["classes"]], [PERSON])
            self.assertEqual([item["found"]["class_id"] for image in listed for item in image["differences"]], [PERSON])
            self.client = self.start()  # 存下来的也一样


class ClassifierTest(CheckCase):
    """开着的分类器从人头里挑后脑勺：越蓝越像。它不判小框，短边不到 80 像素；模型的框是图片边长的八分之三。"""

    BACK = 2
    FACE, BACK_OF_HEAD = (0, 0.9, 0.1), (0, 0.9, 0.8)  # 模型看最亮的那个颜色，都说是人头
    SMALL, LARGE = 200, 240  # 框是 75 和 90 像素

    def setUp(self):
        super().setUp()
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["后脑勺"]}), 201)
        training = Training("2026-01-01T00:00:00+00:00", 1.25, 64, 8, 2, BoxPair(20, 20), CertaintyPair([0.1], [0.9]))
        classifier = Classifier(ClassifierKind.SMALL_CNN, HEAD, self.BACK, "2026-01-01T00:00:00+00:00", training=training)
        project = self.client.app.state.runtime.projects.get(self.project["id"])
        ClassifiersRepository().save_trained(project, classifier, blue_classifier())

    def one(self, colour: tuple[float, ...], class_id: int, side: int) -> str:
        """只有一个头的图。"""
        return self.add([colour, None, None, None], [label(class_id, 0)], side=side)

    def test_large_boxes_are_told_apart(self):
        self.one(self.FACE, HEAD, self.LARGE)
        self.one(self.BACK_OF_HEAD, self.BACK, self.LARGE)
        wrong = {
            self.one(self.FACE, self.BACK, self.LARGE): HEAD,
            self.one(self.BACK_OF_HEAD, HEAD, self.LARGE): self.BACK,
        }
        check = self.check()
        self.assertEqual((check["counts"], check["skipped"]), ({"missing": 0, "extra": 0, "class": 2, "shifted": 0}, []))
        self.assertEqual(
            {image["name"]: image["differences"][0]["found"]["class_id"] for image in self.listed()["images"]}, wrong
        )

    def test_small_boxes_are_not(self):
        """D3b：小框它没判，标成人头还是后脑勺，都算对得上；以后标注改了重新比，也还是这条规矩。"""
        names = [
            self.one(colour, class_id, self.SMALL)
            for colour in (self.FACE, self.BACK_OF_HEAD) for class_id in (HEAD, self.BACK)
        ]
        self.assertEqual(self.check()["differing"], 0)
        self.ok(self.save(self.key, names[0], [label(PERSON, 0)]))  # 别的类别照样说
        self.ok(self.save(self.key, names[1], [label(self.BACK, 0), label(self.BACK, 3)]))
        self.assertEqual(self.check()["counts"], {"missing": 0, "extra": 1, "class": 1, "shifted": 0})
        self.client = self.start()
        self.ok(self.save(self.key, names[0], [label(self.BACK, 0)]))
        self.assertEqual(self.image(names[0])["differences"], [])

    def test_switched_off_it_has_no_say(self):
        """D3a：关掉分类器，模型就标不出后脑勺了：标成后脑勺的不比，压在上面的人头也不算漏标。"""
        self.one(self.FACE, HEAD, self.LARGE)
        self.one(self.BACK_OF_HEAD, self.BACK, self.LARGE)
        self.one(self.BACK_OF_HEAD, self.BACK, self.SMALL)
        self.ok(self.client.patch(f"{self.url}/classifiers/1-2", json={"enabled": False}))
        check = self.check()
        self.assertEqual((check["differing"], check["skipped"]), (0, [{"class_id": self.BACK, "boxes": 2}]))


class RunTest(CheckCase):
    SEEN = [(PERSON, 0.9), None, None, None]

    def setUp(self):
        super().setUp()
        self.three = [self.add(self.SEEN, []) for _ in range(3)]  # 每张漏标一个

    def stop(self, job: dict) -> None:
        self.ok(self.client.delete(f"{self.url}/jobs/{job['id']}"))

    def test_in_one_queue_with_auto_labelling(self):
        """都要用模型，一次一个：排队就行，不用人等前面的做完再来点。"""
        other = self.batch("要标的")
        self.add(self.SEEN, None, key=other)
        with self.held() as reached:
            body = {"model": "best", "confidence": 0.5, "batches": [other]}
            first = self.ok(self.client.post(f"{self.url}/auto-label", json=body), 202)
            self.assertTrue(reached.wait(10))
            second = self.ok(self.begin(), 202)
            self.assertEqual(second["status"], "queued")
            self.fails(self.begin(), 409, "CHECK_BUSY")  # 排着队的也算
            self.assertEqual(self.wait_a_moment(second), "queued")
        self.assertEqual((self.wait(first)["status"], self.wait(second)["status"]), ("finished", "finished"))
        self.assertEqual(self.latest()["differing"], 3)

    def wait_a_moment(self, job: dict) -> str:
        """给它时间开始；返回还是不是原来的状态。"""
        threading.Event().wait(0.2)
        jobs = self.ok(self.client.get(f"{self.url}/jobs"))["jobs"]
        return next(item["status"] for item in jobs if item["id"] == job["id"])

    def test_batches_in_use(self):
        """这批图片正被别的任务用着，照框架的规矩回 BATCH_BUSY；检查的时候也不许删、不许挪。"""
        self.add(self.SEEN, None)
        with self.held() as reached:
            body = {"model": "best", "confidence": 0.5, "batches": [self.key]}
            job = self.ok(self.client.post(f"{self.url}/auto-label", json=body), 202)
            self.assertTrue(reached.wait(10))
            self.assertIn("正在自动标注", self.fails(self.begin(), 409, "BATCH_BUSY"))
        self.wait(job)
        with self.held() as reached:
            job = self.ok(self.begin(), 202)
            self.assertTrue(reached.wait(10))
            deleted = self.client.delete(f"{self.url}/batches/{self.key}")
            self.assertIn("正在标注质检", self.fails(deleted, 409, "BATCH_BUSY"))
            other = self.batch("另一批")
            self.add(self.SEEN, [], key=other)
            self.assertIn("标注质检正在进行", self.fails(self.begin(batches=[other]), 409, "CHECK_BUSY"))  # 一个项目一次
        self.wait(job)

    def test_what_is_found_can_be_seen_and_handled_while_it_runs(self):
        with self.held(at=3) as reached:
            job = self.ok(self.begin(), 202)
            self.assertTrue(reached.wait(10))
            check = self.latest()
            self.assertEqual(
                [check[key] for key in ("status", "done", "total", "differing", "finished_at")], ["running", 2, 3, 2, None]
            )
            self.assertEqual(self.names(), self.three[:2])
            body = {"check": check["id"], "action": "apply"}
            self.ok(self.client.post(f"{self.url}/label-check/images/{self.three[0]}", json=body))
            self.ok(self.client.post(f"{self.url}/label-check/images/{self.three[1]}", json=body | {"action": "keep"}))
        self.assertEqual(self.wait(job)["status"], "finished")
        for _ in range(2):
            self.assertEqual((self.latest()["id"], self.latest()["open"]), (check["id"], 1))
            self.assertEqual([self.states(image)[0][2] for image in self.listed()["images"]], ["applied", "kept", "open"])
            self.client = self.start()  # 跑着的时候处理的，也一起存下来了

    def test_stopping_keeps_what_was_compared(self):
        with self.held(at=2) as reached:
            job = self.ok(self.begin(), 202)
            self.assertTrue(reached.wait(10))
            self.stop(job)
        self.assertEqual(self.wait(job)["status"], "cancelled")
        for _ in range(2):
            check = self.latest()
            self.assertEqual(
                [check[key] for key in ("status", "done", "total", "differing", "error")], ["cancelled", 2, 3, 2, None]
            )
            self.assertEqual(self.names(), self.three[:2])
            self.client = self.start()

    def test_the_backend_stopped_half_way(self):
        """检查到一半，后端要重启（比如升级）：手上这张做完，比出来的先存好再退。"""
        stopping = threading.Thread(target=self.client.__exit__, args=(None, None, None))
        with self.held(at=2) as reached:
            self.ok(self.begin(), 202)
            self.assertTrue(reached.wait(10))
            stopping.start()
            threading.Event().wait(0.3)
        stopping.join(20)
        self.client = self.start()
        check = self.latest()
        self.assertEqual((check["status"], check["done"], self.names()), ("cancelled", 2, self.three[:2]))

    def test_an_image_skipped_after_the_start_is_not_compared(self):
        with self.held() as reached:
            job = self.ok(self.begin(), 202)
            self.assertTrue(reached.wait(10))
            self.ok(self.save(self.key, self.three[2], [], "skipped"))
        self.assertEqual(self.finish(job), "比了 2 张，2 张和模型对不上，一共 2 处")
        check = self.latest()
        self.assertEqual((check["total"], check["done"], check["compared"]), (3, 3, 2))

    def test_labels_saved_while_the_model_looks(self):
        """模型正在算的时候，人改好了这一张：结果里马上就是对得上的。"""
        with self.held() as reached:
            job = self.ok(self.begin(), 202)
            self.assertTrue(reached.wait(10))
            self.ok(self.save(self.key, self.three[0], [label(PERSON, 0)]))
        self.finish(job)
        self.assertEqual(self.image(self.three[0])["differences"], [])

    def test_failing_before_the_first_image_keeps_the_last_result(self):
        """模型加载不了、类别一个也对不上、还没比就停了：上一次的结果还在，重启以后也在。"""
        last = self.check()
        self.add_model(["猫", "狗", "鸟"], name="cats")
        self.add_model(name="broken")
        (self.root / "models" / "broken.onnx").write_bytes(b"not a model")
        for model, reason in (("broken", "加载不了模型"), ("cats", "一个也没对上")):
            ended = self.wait(self.ok(self.begin(model=model), 202))
            self.assertEqual(ended["status"], "failed")
            self.assertIn(reason, ended["error"])
        other = self.batch("要标的")
        self.add(self.SEEN, None, key=other)
        with self.held() as reached:
            body = {"model": "best", "confidence": 0.5, "batches": [other]}
            first = self.ok(self.client.post(f"{self.url}/auto-label", json=body), 202)
            self.assertTrue(reached.wait(10))
            waiting = self.ok(self.begin(), 202)
            self.stop(waiting)
        self.wait(first)
        self.assertEqual(self.wait(waiting)["status"], "cancelled")
        for _ in range(2):
            self.assertEqual((self.latest(), self.names()), (last, self.three))
            self.client = self.start()

    def test_failing_half_way_keeps_what_was_compared(self):
        self.check(confidence=0.9)
        real, calls = OnnxDetector.detect, []

        def detect(detector, *args):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("内部细节")
            return real(detector, *args)

        with mock.patch.object(OnnxDetector, "detect", detect):
            ended = self.wait(self.ok(self.begin(), 202))
        self.assertEqual(ended["status"], "failed")
        self.assertNotIn("内部细节", ended["error"])
        check = self.latest()
        self.assertEqual((check["status"], check["done"], check["confidence"]), ("failed", 1, 0.3))
        self.assertEqual(check["error"], ended["error"])
        self.assertEqual(self.names(), self.three[:1])

    def test_a_class_deleted_meanwhile_stops_it(self):
        with self.held() as reached:
            job = self.ok(self.begin(), 202)
            self.assertTrue(reached.wait(10))
            self.ok(self.client.delete(f"{self.url}/classes/{HEAD}"))
        self.assertIn("有类别被删除了", self.wait(job)["error"])

    def test_a_new_check_replaces_the_old_one(self):
        first = self.check()
        for name in self.three:
            self.ok(self.save(self.key, name, [label(PERSON, 0)]))
        second = self.check()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual((second["differing"], self.names()), (0, []))

    def test_requests_that_make_no_sense(self):
        self.fails(self.begin(model="没有"), 404, "MODEL_NOT_FOUND")
        self.fails(self.begin(batches=[self.key, "没有这一批"]), 404, "BATCH_NOT_FOUND")
        for changes in (
            {"batches": []}, {"confidence": 0}, {"confidence": 1}, {"iou": 0.05}, {"iou": 0.95}, {"model": "../x"},
        ):
            with self.subTest(changes):
                self.fails(self.begin(**changes), 422, "VALIDATION_ERROR")
        body = {"model": "best", "confidence": 0.3, "batches": [self.key]}
        self.finish(self.ok(self.client.post(f"{self.url}/label-check", json=body), 202))
        self.assertEqual(self.latest()["iou"], 0.5)  # 不写就是一半


class StoreTest(FixCase):
    """结果存在项目文件夹里：后端重启、升级以后都还在，拷到别的机器上也带着。"""

    def setUp(self):
        super().setUp()
        self.file = self.root / "label_check.jsonl"

    def restart(self) -> None:
        self.client = self.start()

    def test_everything_is_there_after_a_restart(self):
        self.done(self.wrong, "apply", [1])
        self.done(self.extra, "keep")
        before = (self.latest(), self.listed())
        self.restart()
        self.assertEqual((self.latest(), self.listed()), before)
        self.assertEqual([self.states(image) for image in self.listed()["images"]], [
            [(0, "class", "open"), (1, "shifted", "applied")], [(0, "extra", "kept")], [(0, "missing", "open")],
        ])
        # 接着能处理、能撤销，撤销了还是一个字节不差
        self.done(self.wrong, "apply", [0])
        self.restart()
        self.done(self.wrong, "undo")
        self.done(self.extra, "undo")
        self.restart()
        self.assertEqual((self.latest()["open"], self.label_files()), (3, self.before))
        self.assertEqual({state for image in self.listed()["images"] for _, _, state in self.states(image)}, {"open"})

    def test_labels_changed_while_the_backend_was_down(self):
        (self.root / "labels" / self.key / f"{self.extra}.txt").write_bytes(b"")
        self.restart()
        self.assertEqual(self.states(self.image(self.extra)), [(1, "missing", "open")])

    def test_a_file_nobody_understands(self):
        """坏了、格式不认识，就当没检查过，别的都照常；再检查一次就又有了。"""
        good = self.file.read_bytes()
        first, *rest = good.splitlines(keepends=True)
        newer = json.loads(first) | {"format": 2}
        for what, content in {
            "空的": b"", "不是 JSON": b"\xff\xfe", "断在第一行": first[:50], "少了一行": first + b"".join(rest[:-1]),
            "坏了一行": first + b"{}\n" + b"".join(rest[1:]), "以后的格式": json.dumps(newer).encode() + b"\n" + b"".join(rest),
            "名字会跑到外面去": good.replace(self.key.encode(), b"..", 2),
        }.items():
            with self.subTest(what):
                self.file.write_bytes(content)
                self.restart()
                self.assertIsNone(self.latest())
                self.assertEqual(self.listed()["images"], [])
                self.assertEqual(len(self.images()), 3)
        self.fails(self.client.post(
            f"{self.url}/label-check/images/{self.wrong}", json={"check": "没有", "action": "apply"}
        ), 404, "CHECK_NOT_FOUND")
        self.assertEqual(self.check()["differing"], 3)

    def test_cut_off_while_writing_the_last_step(self):
        """处理一处的时候断了电，最后一行只写了一半：只丢这一下，接着处理也不会和那半行连在一起。"""
        self.done(self.extra, "keep")
        self.done(self.wrong, "keep")
        self.file.write_bytes(self.file.read_bytes()[:-40])
        self.restart()
        self.assertEqual(self.names(open_only=True), [self.wrong, self.missing])
        self.done(self.missing, "keep")
        self.restart()
        self.assertEqual(self.names(open_only=True), [self.wrong])

    def test_not_saved_when_the_check_ended(self):
        """检查结束的那一刻磁盘满了：文件里还是上一次的。以后处理的不能添到它后面去，两次的结果会混在一起。"""
        with mock.patch.object(LabelChecksRepository, "save", side_effect=OSError(28, "No space left on device")):
            check = self.check(confidence=0.75)  # 没把握的那个漏标，这次不报了
        self.assertEqual((check["status"], self.names()), ("finished", [self.wrong, self.extra]))
        self.done(self.extra, "keep")
        self.restart()
        self.assertEqual((self.latest()["id"], self.names()), (check["id"], [self.wrong, self.extra]))
        self.assertEqual(self.names(open_only=True), [self.wrong])

    def test_somebody_deleted_the_file(self):
        self.file.unlink()
        self.done(self.extra, "keep")
        self.restart()
        self.assertEqual(self.names(open_only=True), [self.wrong, self.missing])

    def test_the_folder_copied_away(self):
        self.done(self.extra, "keep")
        shutil.copytree(self.root, self.root.with_name("拷走的"))
        there = next(item for item in self.ok(self.client.get("/api/projects"))["projects"] if item["path"].endswith("拷走的"))
        here, self.url = self.url, f"/api/projects/{there['id']}"
        self.assertEqual(self.names(open_only=True), [self.wrong, self.missing])
        self.done(self.missing, "keep")
        self.url = here
        self.assertEqual(self.names(open_only=True), [self.wrong, self.missing])  # 两份互不影响

    def test_read_only_when_somebody_looks(self):
        with mock.patch.object(LabelChecksRepository, "load", autospec=True, side_effect=LabelChecksRepository.load) as load:
            self.restart()
            self.ok(self.client.get("/api/projects"))
            self.images()
            self.assertEqual(load.call_count, 0)
            for _ in range(3):
                self.latest()
            self.assertEqual(load.call_count, 1)


if __name__ == "__main__":
    unittest.main()
