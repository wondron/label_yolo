"""框分类器：把一个类别的框分成两类。人标过的绝不动；检验出来的数，就是以后用的那个文件的。"""

import contextlib
import io
import json
import re
import sys
import threading
import unittest
import zipfile
from collections.abc import Callable, Sequence
from unittest import mock

import cv2
import numpy as np

from app.clients.box_classifier import BoxModel, cut
from app.clients.detector import OnnxDetector
from app.core.constants import BACKEND_DIR
from app.repositories.classifiers import CertaintyPair
from app.repositories.images import ImagesRepository
from app.services import box_classifiers
from tests.onnx_models import blue_classifier, save_colour_model
from tests.support import AppCase, box

HEAD, BACK = 1, 2  # 项目里的「人头」「后脑勺」
FACE_BLUE, BACK_BLUE = 20, 250  # 假的分类器看蓝不蓝：越蓝越像后脑勺，见 blue_classifier
CAN_TRAIN = box_classifiers.training_problem() is None
README = BACKEND_DIR.parent / "README.md"


def png(pixels: np.ndarray) -> bytes:
    return cv2.imencode(".png", pixels)[1].tobytes()


def sheet(blues: Sequence[int], *, side: int, tag: int) -> tuple[bytes, list[dict]]:
    """一张图，排着几个 side x side 的方块，各有各的蓝；和上面的标注：蓝的是后脑勺，别的是人头。"""
    columns, cell = 4, side + 40
    height, width = cell * -(-len(blues) // columns), cell * columns
    pixels = np.full((height, width, 3), 128, np.uint8)
    pixels[0, 0] = tag % 256, tag // 256, 0  # 每张图的内容都不一样
    boxes = []
    for index, blue in enumerate(blues):
        left, top = index % columns * cell + 20, index // columns * cell + 20
        pixels[top : top + side, left : left + side] = blue, 40, 40
        boxes.append(box(
            BACK if blue > 128 else HEAD, left / width, top / height, (left + side) / width, (top + side) / height
        ))
    return png(pixels), boxes


class FakeTrainer:
    """装作训练：记下收到了什么，还一个现成的模型。gate 没打开就一直训练着。"""

    EPOCHS = 3

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.started = threading.Event()
        self.gate = threading.Event()
        self.gate.set()
        self.released = 0

    def pick_device(self, **_) -> str:
        return "cpu"

    def train(self, crops, picked, *, flip, device, check, on_epoch) -> bytes:
        self.calls.append({"crops": crops.copy(), "picked": picked.copy(), "flip": flip})
        on_epoch()
        self.started.set()
        while not self.gate.wait(0.01):
            check()
        return blue_classifier()

    def release_memory(self) -> None:
        self.released += 1


class CutTest(unittest.TestCase):
    """别的程序要照 README 一步不差地做，所以每一种情况都另外算一遍来对。"""

    image = np.random.default_rng(0).integers(0, 255, (120, 160, 3), np.uint8)

    def square(self, left: int, top: int, edge: int) -> np.ndarray:
        """按坐标一个个取，图片外面的取最近的边缘像素。"""
        rows, columns = np.arange(top, top + edge).clip(0, 119), np.arange(left, left + edge).clip(0, 159)
        return self.image[np.ix_(rows, columns)]

    def test_where_the_square_is(self):
        for corners, place in {
            (50, 40, 101.2, 70): (44, 23, 64),  # 边长 51.2 x 1.25 = 64，正好不用缩放
            (0, 0, 51.2, 30): (-6, -17, 64),  # 贴着左上角：左边、上边要补
            (110, 100, 160, 120): (104, 79, 63),  # 贴着右下角
            (0, 0, 160, 120): (-20, -40, 200),  # 整张图：四边都要补，再缩小
            (9, 20, 13, 22): (9, 19, 5),  # 正好在 8.5、18.5：往上取，不是往偶数靠
            (30, 30, 32, 31): (30, 29, 3),  # 边长正好 2.5，也是往上取
        }.items():
            with self.subTest(corners=corners):
                expected = self.square(*place)
                if place[2] != 64:
                    shrink = place[2] > 64
                    expected = cv2.resize(expected, (64, 64), interpolation=cv2.INTER_AREA if shrink else cv2.INTER_LINEAR)
                np.testing.assert_array_equal(cut(self.image, corners, scale=1.25, size=64), expected)

    def test_a_file_that_is_not_a_model(self):
        for data in (b"", b"not a model", blue_classifier()[:100]):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                BoxModel(data)


class ThresholdTest(unittest.TestCase):
    def test_what_is_kept_answers_like_the_model_would(self):
        """每个框的把握只存 4 位小数，可是换成哪个阈值，数出来的都要和没取过整的一样。正好等于阈值的不算挑出来。"""
        exact = np.random.default_rng(0).uniform(0, 1, 2000).tolist() + [0.5, 0.50000001, 0.49999999, 0.66669999, 0.6667]
        kept = sorted(map(box_classifiers._short, exact))
        for threshold in (0, 0.5, 0.6667, 0.7, 0.9999, 1):
            with self.subTest(threshold=threshold):
                found = box_classifiers.check_at(CertaintyPair(base=kept, picked=kept), threshold)
                self.assertEqual(found.picked_right, sum(certainty > threshold for certainty in exact))
                self.assertEqual(found.base_right, len(exact) - found.picked_right)


@unittest.skipUnless(CAN_TRAIN, "没装 PyTorch 或 onnx，不测真的训练")
class TrainerTest(unittest.TestCase):
    """真的训练，用 CPU。小图是现场画的：一类横条纹，一类竖条纹。"""

    @classmethod
    def setUpClass(cls):
        from app.clients import box_trainer

        cls.trainer = box_trainer

    def stripes(self, across: int, down: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
        """across 张横的（原来的类别），down 张竖的（挑出来的类别），粗细、深浅、颜色都随机。"""
        random = np.random.default_rng(seed)
        crops = []
        for index in range(across + down):
            wave = np.sin(np.arange(64) * random.uniform(0.4, 1.0) + random.uniform(0, 6))
            lines = np.tile(wave[:, None] if index < across else wave[None, :], (1, 64) if index < across else (64, 1))
            colour = random.uniform(40, 110, 3)
            crops.append(np.clip(128 + lines[..., None] * colour + random.normal(0, 12, (64, 64, 3)), 0, 255))
        return np.array(crops, np.uint8), np.arange(across + down) >= across

    def train(self, crops, picked, **more) -> bytes:
        options = {"flip": True, "device": "cpu", "check": lambda: None, "on_epoch": lambda: None} | more
        return self.trainer.train(crops, picked, **options)

    def test_it_learns_even_when_one_class_is_rare(self):
        epochs = []
        model = self.train(*self.stripes(60, 8, seed=1), on_epoch=lambda: epochs.append(1))
        self.assertEqual(len(epochs), self.trainer.EPOCHS)
        crops, picked = self.stripes(40, 40, seed=2)  # 没见过的
        found = np.array(BoxModel(model).certainties(crops)) > 0.5
        self.assertGreaterEqual((found == picked)[~picked].mean(), 0.95)
        self.assertGreaterEqual((found == picked)[picked].mean(), 0.95)

    def test_the_same_boxes_give_the_same_model(self):
        crops, picked = self.stripes(30, 20, seed=3)
        with mock.patch.object(self.trainer, "EPOCHS", 3):
            first, again, no_flip = (
                BoxModel(self.train(crops, picked, flip=flip)).certainties(crops) for flip in (True, True, False)
            )
        self.assertEqual(first, again)
        self.assertNotEqual(first, no_flip)

    def test_opencv_reads_what_was_trained(self):
        import torch

        crops, picked = self.stripes(30, 20, seed=4)
        with mock.patch.object(self.trainer, "EPOCHS", 3):
            net = self.trainer.fit(crops, picked, flip=True, device="cpu", check=lambda: None, on_epoch=lambda: None)
        with torch.no_grad():
            wanted = net(torch.from_numpy(crops).permute(0, 3, 1, 2).float()).softmax(1)[:, 1].numpy()
        np.testing.assert_allclose(BoxModel(self.trainer.export(net)).certainties(crops), wanted, atol=0.005)

    def test_it_can_be_stopped(self):
        class Stop(Exception):
            pass

        def stop():
            raise Stop

        with self.assertRaises(Stop):
            self.train(*self.stripes(12, 12, seed=5), check=stop)


class ClassifierCase(AppCase):
    """项目里多一个「后脑勺」；训练是假的，除非测试里自己换回来。"""

    fake = True

    def setUp(self):
        super().setUp()
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["后脑勺"]}), 201)
        self.trainer = FakeTrainer()
        self.addCleanup(self.trainer.gate.set)
        self.tag = 0
        if self.fake:
            for name, value in (("training_problem", lambda: None), ("_load_trainer", lambda: self.trainer)):
                patcher = mock.patch.object(box_classifiers, name, value)
                patcher.start()
                self.addCleanup(patcher.stop)

    # -- 常用的几步 ----------------------------------------------------------------------------

    def add_sheet(self, key: str, blues: Sequence[int], *, side: int = 90, status: str = "done") -> str:
        self.tag += 1
        data, boxes = sheet(blues, side=side, tag=self.tag)
        name = self.ok(self.upload(key, f"s{self.tag}.png", data), 201)["name"]
        self.ok(self.save(key, name, boxes, status))
        return name

    def label_enough(self, key: str | None = None) -> str:
        """10 张图，每张 3 个人头、3 个后脑勺：前 8 张训练，后 2 张检验。"""
        key = key or self.batch("标好的")
        for _ in range(10):
            self.add_sheet(key, [FACE_BLUE, BACK_BLUE] * 3)
        return key

    def create_classifier(self, base: int = HEAD, picked: int = BACK):
        return self.client.post(f"{self.url}/classifiers", json={"base_class": base, "picked_class": picked})

    def train(self, name: str = "1-2", **options):
        return self.client.post(f"{self.url}/classifiers/{name}/train", json=options)

    def change(self, name: str = "1-2", **options) -> dict:
        return self.ok(self.client.patch(f"{self.url}/classifiers/{name}", json=options))

    def classifiers(self) -> list[dict]:
        return self.ok(self.client.get(f"{self.url}/classifiers"))["classifiers"]

    def ready(self) -> str:
        """建好、训练好一个。"""
        key = self.label_enough()
        self.ok(self.create_classifier(), 201)
        self.finish(self.ok(self.train(), 202))
        return key

    def files(self) -> list[str]:
        return sorted(path.name for path in (self.root / "classifiers").iterdir())


class TrainingTest(ClassifierCase):
    def test_from_labelled_boxes_to_a_result(self):
        key = self.label_enough()
        created = self.ok(self.create_classifier(), 201)
        self.assertEqual((created["name"], created["kind"]), ("1-2", "small_cnn"))
        self.assertEqual((created["base_class"], created["picked_class"]), (HEAD, BACK))
        self.assertEqual((created["threshold"], created["min_side"]), (0.5, 80))
        self.assertEqual((created["flip"], created["enabled"]), (True, True))
        self.assertEqual((created["problem"], created["training"]), ("还没有训练", None))
        job = self.ok(self.train(), 202)
        self.assertEqual((job["kind"], job["title"], job["subject"], job["target"]), ("train", "训练分类器", "人头 / 后脑勺", "1-2"))
        self.assertEqual((job["batches"], job["total"]), ([key], 10))
        self.assertEqual(
            self.finish(job),
            "用 24 个「人头」、24 个「后脑勺」训练好了。"
            "拿没训练过的框检验，阈值 0.5 时认对「人头」6 / 6（100.0%），「后脑勺」6 / 6（100.0%）",
        )
        call = self.trainer.calls[0]
        self.assertEqual((call["crops"].shape, call["flip"]), ((48, 64, 64, 3), True))
        self.assertEqual(
            call["crops"][:, 32, 32, 0].tolist(), [BACK_BLUE if picked else FACE_BLUE for picked in call["picked"]]
        )
        self.assertEqual(self.trainer.released, 1)
        trained = self.classifiers()[0]
        self.assertIsNone(trained["problem"])
        training = trained["training"]
        self.assertEqual((training["train_images"], training["val_images"], training["warning"]), (8, 2, None))
        self.assertEqual(training["train_boxes"], {"base": 24, "picked": 24})
        self.assertEqual(training["val_boxes"], {"base": 6, "picked": 6})
        self.assertEqual([row["threshold"] for row in training["table"]], [0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99])
        self.assertEqual(self.files(), ["1-2.json", "1-2_1.onnx"])

    def test_only_confirmed_and_large_boxes_count(self):
        key = self.label_enough()
        self.add_sheet(key, [FACE_BLUE, BACK_BLUE], side=79)  # 差一个像素
        self.add_sheet(key, [FACE_BLUE, FACE_BLUE, BACK_BLUE], side=80)  # 正好够
        self.add_sheet(key, [BACK_BLUE] * 4, status="skipped")
        waiting = self.add_sheet(key, [BACK_BLUE] * 4)  # 改成待确认的
        (self.root / "labels" / key / f"{waiting}.txt").rename(self.root / "labels" / key / f"{waiting}.auto")
        empty = self.batch("没标的")
        self.ok(self.create_classifier(), 201)
        url = f"{self.url}/classifiers/1-2/boxes"
        self.assertEqual(self.ok(self.client.get(url)), {"min_side": 80, "needed": 20, "batches": [
            {"batch": key, "base": {"total": 33, "large": 32}, "picked": {"total": 32, "large": 31}},
            {"batch": empty, "base": {"total": 0, "large": 0}, "picked": {"total": 0, "large": 0}},
        ]})
        counts = self.ok(self.client.get(url, params={"min_side": 79}))
        self.assertEqual(counts["batches"][0]["picked"], {"total": 32, "large": 32})
        self.fails(self.client.get(url, params={"min_side": 7}), 422, "VALIDATION_ERROR")
        self.finish(self.ok(self.train(), 202))
        boxes = self.classifiers()[0]["training"]
        self.assertEqual(boxes["train_boxes"]["base"] + boxes["val_boxes"]["base"], 32)
        self.assertEqual(boxes["train_boxes"]["picked"] + boxes["val_boxes"]["picked"], 31)

    def test_only_the_chosen_batches(self):
        first, second = self.label_enough(), self.batch("另一批")
        self.add_sheet(second, [FACE_BLUE + 1] * 4)
        self.ok(self.create_classifier(), 201)
        job = self.ok(self.train(batches=[first]), 202)
        self.assertEqual(job["batches"], [first])
        self.finish(job)
        for keys in ([first, second], [second, first]):  # 点的先后不影响训练出来的
            self.finish(self.ok(self.train(batches=keys), 202))
        one, both, again = (call["crops"] for call in self.trainer.calls)
        self.assertEqual((len(one), len(both)), (48, 52))
        np.testing.assert_array_equal(both, again)
        self.fails(self.train(batches=["没有"]), 404, "BATCH_NOT_FOUND")

    def test_too_few_boxes_are_explained(self):
        key = self.batch()
        self.add_sheet(key, [BACK_BLUE] * 20, side=60)
        for _ in range(4):
            self.add_sheet(key, [FACE_BLUE] * 6 + [BACK_BLUE])
        self.ok(self.create_classifier(), 201)
        detail = self.fails(self.train(), 422, "TOO_FEW_BOXES")
        self.assertEqual(
            detail,
            "「后脑勺」标好的框一共 24 个，其中短边不小于 80 像素的 4 个，至少要 20 个。请多标一些，或者把最小边调小再训练",
        )
        self.finish(self.ok(self.train(min_side=60), 202))

    def test_boxes_must_be_spread_over_pictures(self):
        self.ok(self.create_classifier(), 201)
        key = self.batch()
        self.add_sheet(key, [FACE_BLUE, BACK_BLUE] * 20)
        self.assertIn("同一张图片", self.fails(self.train(), 422, "TOO_FEW_BOXES"))
        for _ in range(8):
            self.add_sheet(key, [FACE_BLUE])
        self.finish(self.ok(self.train(), 202))
        other = self.batch("后脑勺全在最后")
        for blue in [FACE_BLUE] * 8 + [BACK_BLUE] * 2:
            self.add_sheet(other, [blue] * 12)
        detail = self.fails(self.train(batches=[other]), 422, "TOO_FEW_BOXES")
        self.assertIn("「后脑勺」只有 0 个够大的框，至少要 10 个", detail)

    def test_images_that_cannot_be_read(self):
        """文件头还在、后面坏了的图片，数框时看不出来，取小图时才知道：跳过它，剩下的不够再报错。"""
        self.label_enough()
        self.ok(self.create_classifier(), 201)
        names = [item["name"] for item in self.images()]
        broken, read = set(names[:2]), ImagesRepository.read
        with mock.patch.object(
            ImagesRepository, "read", lambda images, *where: None if where[-1] in broken else read(images, *where)
        ):
            self.assertIn("用 18 个「人头」、18 个「后脑勺」训练好了", self.finish(self.ok(self.train(), 202)))
            self.assertEqual(self.classifiers()[0]["training"]["train_images"], 6)
            broken.update(names[2:5])
            ended = self.wait(self.ok(self.train(), 202))
        self.assertIn("「人头」只有 9 个够大的框，至少要 10 个", ended["error"])

    def test_sizes_follow_the_files(self):
        key = self.batch()
        name = self.add_sheet(key, [FACE_BLUE, BACK_BLUE])
        self.ok(self.create_classifier(), 201)

        def large() -> int:
            url = f"{self.url}/classifiers/1-2/boxes"
            return self.ok(self.client.get(url))["batches"][0]["base"]["large"]

        self.assertEqual(large(), 1)
        path = self.root / "images" / key / f"{name}.png"
        path.write_bytes(png(np.zeros((65, 260, 3), np.uint8)))  # 小了一半
        self.assertEqual(large(), 0)
        path.write_bytes(png(np.zeros((130, 520, 3), np.uint8)))
        with mock.patch("app.repositories.images.read_size", return_value=None):  # 文件头看不懂，就解码
            self.assertEqual(large(), 1)

    def test_nothing_to_check_with(self):
        key = self.batch()
        for blues in [[FACE_BLUE, BACK_BLUE] * 3] * 8 + [[FACE_BLUE]] * 2:  # 最后两张里没有后脑勺
            self.add_sheet(key, blues)
        self.ok(self.create_classifier(), 201)
        self.assertIn("没有「后脑勺」的框，看不出它准不准", self.finish(self.ok(self.train(), 202)))
        trained = self.classifiers()[0]
        self.assertIsNone(trained["problem"])  # 照样能用
        self.assertIn("看不出它准不准", trained["training"]["warning"])
        self.assertEqual(trained["training"]["val_boxes"], {"base": 2, "picked": 0})

    def test_a_class_with_too_many_boxes_is_sampled(self):
        self.label_enough()
        self.ok(self.create_classifier(), 201)
        chosen = []
        for _ in range(2):
            with mock.patch.object(box_classifiers, "_MAX_BOXES", 25):
                self.finish(self.ok(self.train(), 202))
            boxes = self.classifiers()[0]["training"]
            for side in ("base", "picked"):
                self.assertEqual(boxes["train_boxes"][side] + boxes["val_boxes"][side], 25)
            chosen.append(self.trainer.calls[-1])
        np.testing.assert_array_equal(chosen[0]["crops"], chosen[1]["crops"])  # 每次抽的一样

    def test_progress_stopping_and_what_is_locked_meanwhile(self):
        key = self.label_enough()
        self.ok(self.create_classifier(), 201)
        self.trainer.gate.clear()
        job = self.ok(self.train(), 202)
        self.assertTrue(self.trainer.started.wait(10))
        now = self.ok(self.client.get(f"{self.url}/jobs"))["jobs"][0]
        self.assertEqual((now["status"], now["note"], now["done"], now["total"]), ("running", "用 CPU 训练", 1, 3))
        self.fails(self.train(), 409, "CLASSIFIER_BUSY")
        self.fails(self.client.delete(f"{self.url}/classifiers/1-2"), 409, "CLASSIFIER_BUSY")
        self.fails(self.client.delete(f"{self.url}/batches/{key}"), 409, "BATCH_BUSY")
        self.ok(self.client.delete(f"{self.url}/jobs/{job['id']}"))
        self.assertEqual(self.wait(job)["status"], "cancelled")
        self.assertEqual((self.trainer.released, self.classifiers()[0]["training"], self.files()), (1, None, ["1-2.json"]))

    def test_stopping_before_the_training_starts(self):
        """图片多的时候，光取小图就要几分钟，也停得下来。"""
        self.label_enough()
        self.ok(self.create_classifier(), 201)
        cutting, gate = threading.Event(), threading.Event()

        def slow_cut(*args, **options) -> np.ndarray:
            cutting.set()
            gate.wait(10)
            return cut(*args, **options)

        with mock.patch.object(box_classifiers, "cut", slow_cut):
            job = self.ok(self.train(), 202)
            self.assertTrue(cutting.wait(10))
            self.ok(self.client.delete(f"{self.url}/jobs/{job['id']}"))
            gate.set()
            self.assertEqual(self.wait(job)["status"], "cancelled")
        self.assertEqual(self.trainer.calls, [])

    def test_training_again_replaces_the_model_but_not_the_choices(self):
        self.ready()
        self.trainer.gate.clear()
        self.trainer.started.clear()
        job = self.ok(self.train(min_side=60, flip=False), 202)
        self.assertTrue(self.trainer.started.wait(10))
        self.change(threshold=0.9, enabled=False)  # 训练到一半改的
        self.trainer.gate.set()
        self.assertIn("阈值 0.9 时", self.finish(job))
        again = self.classifiers()[0]
        self.assertEqual((again["threshold"], again["enabled"], again["min_side"], again["flip"]), (0.9, False, 60, False))
        self.assertEqual(self.files(), ["1-2.json", "1-2_2.onnx"])
        self.assertFalse(self.trainer.calls[-1]["flip"])
        self.finish(self.ok(self.train(), 202))  # 没写的接着用上一次的
        self.assertEqual((self.classifiers()[0]["min_side"], self.trainer.calls[-1]["flip"]), (60, False))

    def test_a_failed_training_keeps_the_old_model(self):
        self.ready()
        before = self.classifiers()
        self.trainer.train = mock.Mock(side_effect=RuntimeError("内部细节"))
        self.assertEqual(self.wait(self.ok(self.train(min_side=50), 202))["status"], "failed")
        self.assertEqual((self.classifiers(), self.files()), (before, ["1-2.json", "1-2_1.onnx"]))
        self.assertEqual(self.trainer.released, 2)

    def test_the_threshold_decides_how_sure_is_sure(self):
        key = self.batch()
        for _ in range(10):  # 蓝是 150 的，把握大约 0.67；250 的大约 0.98
            self.add_sheet(key, [FACE_BLUE] * 3 + [150, BACK_BLUE, BACK_BLUE])
        self.ok(self.create_classifier(), 201)
        self.finish(self.ok(self.train(), 202))
        training = self.classifiers()[0]["training"]
        self.assertEqual(training["current"], {"threshold": 0.5, "base_right": 6, "picked_right": 6})
        self.assertEqual({row["threshold"]: row["picked_right"] for row in training["table"]},
                         {0.5: 6, 0.6: 6, 0.7: 4, 0.8: 4, 0.9: 4, 0.95: 4, 0.98: 0, 0.99: 0})
        changed = self.change(threshold=0.66666)  # 表里没有的也算得出来
        self.assertEqual(changed["training"]["current"], {"threshold": 0.6667, "base_right": 6, "picked_right": 6})
        self.assertEqual(self.change(threshold=0.01)["training"]["current"]["base_right"], 0)  # 人头的把握大约 0.03
        for wrong in (-0.1, 1.1, "高"):
            self.fails(self.client.patch(f"{self.url}/classifiers/1-2", json={"threshold": wrong}), 422, "VALIDATION_ERROR")

    def test_without_the_training_packages(self):
        """没装 PyTorch：训练说清楚缺什么，别的都照常。"""
        key = self.ready()
        mock.patch.stopall()
        with mock.patch.dict(sys.modules, {"torch": None, "onnx": None}):
            listed = self.ok(self.client.get(f"{self.url}/classifiers"))
            self.assertIn("pip install torch onnx", listed["training_problem"])
            self.assertIsNone(listed["classifiers"][0]["problem"])
            self.assertIn("没有 PyTorch 和 onnx", self.fails(self.train(), 503, "TRAINER_UNAVAILABLE"))
            self.assertEqual(self.client.get(f"{self.url}/classifiers/1-2/download").status_code, 200)
        with mock.patch.dict(sys.modules, {"torch": json, "onnx": None}):  # 有 PyTorch（拿别的模块装的），缺 onnx
            self.assertIn("pip install onnx，", self.ok(self.client.get(f"{self.url}/classifiers"))["training_problem"])
        self.assertEqual(key, self.images()[0]["batch"])


class ManagingTest(ClassifierCase):
    def test_a_class_belongs_to_one_classifier(self):
        self.ok(self.create_classifier(), 201)
        for base, picked in ((HEAD, BACK), (BACK, HEAD), (0, BACK)):
            self.assertIn("人头 / 后脑勺", self.fails(self.create_classifier(base, picked), 409, "CLASSIFIER_EXISTS"))
        self.fails(self.create_classifier(0, 0), 422, "VALIDATION_ERROR")
        self.fails(self.create_classifier(0, 3), 404, "CLASS_NOT_FOUND")
        self.ok(self.client.delete(f"{self.url}/classifiers/1-2"), 204)
        self.ok(self.create_classifier(0, BACK), 201)

    def test_deleting_it_takes_only_its_own_files(self):
        key = self.ready()
        self.ok(self.client.delete(f"{self.url}/classifiers/1-2"), 204)
        self.assertEqual((self.classifiers(), self.files()), ([], []))
        self.assertEqual({item["status"] for item in self.images() if item["batch"] == key}, {"done"})

    def test_names_never_become_paths(self):
        self.ok(self.create_classifier(), 201)
        (self.root / "outside.json").write_text("{}", "utf-8")
        for name in ("0-1", "2-1", "%2e%2e", "..%5Coutside", "1-2.json", "01-2"):
            with self.subTest(name=name):
                url = f"{self.url}/classifiers/{name}"
                for response in (
                    self.client.delete(url), self.client.patch(url, json={"enabled": False}),
                    self.client.get(f"{url}/download"), self.client.get(f"{url}/boxes"),
                    self.client.post(f"{url}/train", json={}),
                ):
                    self.fails(response, 404, "CLASSIFIER_NOT_FOUND")
        self.assertTrue((self.root / "outside.json").exists())

    def test_deleting_a_class_takes_its_classifier_along(self):
        key = self.ready()
        self.ok(self.client.patch(f"{self.url}/classes/{BACK}", json={"name": "背对"}))  # 改名不影响它
        self.assertIsNone(self.classifiers()[0]["problem"])
        self.fails(self.client.delete(f"{self.url}/classes/{BACK}"), 409, "CLASS_IN_USE")
        self.assertEqual(len(self.classifiers()), 1)
        self.ok(self.client.delete(f"{self.url}/batches/{key}"), 204)
        self.ok(self.client.delete(f"{self.url}/classes/{BACK}"))
        self.assertEqual((self.classifiers(), self.files()), ([], []))

    def test_files_changed_outside(self):
        self.ready()
        folder = self.root / "classifiers"
        good = (folder / "1-2.json").read_text("utf-8")
        model = (folder / "1-2_1.onnx").read_bytes()
        (folder / "1-2_1.onnx").unlink()
        self.assertIn("重新训练", self.classifiers()[0]["problem"])
        (folder / "1-2_1.onnx").write_bytes(model)
        (self.root / "classes.txt").write_text("人\n人头\n", "utf-8")
        self.assertIn("类别已经不在了", self.classifiers()[0]["problem"])
        (self.root / "classes.txt").write_text("人\n人头\n后脑勺\n", "utf-8")
        for bad in (
            "{", good.replace("small_cnn", "以后的"), good.replace('"picked_class": 2', '"picked_class": 0'),
            good.replace("1-2_1.onnx", "../1-2_1.onnx"), good.replace('"1-2_1.onnx"', "null"),
        ):
            with self.subTest(bad=bad[:20]):
                self.assertNotEqual(bad, good)
                (folder / "1-2.json").write_text(bad, "utf-8")
                self.assertEqual(self.classifiers(), [])  # 跳过，不影响别的
        self.ok(self.create_classifier(), 201)  # 再建一次就换掉它


class LabellingTest(ClassifierCase):
    """自动标注用上分类器。检测模型看红不红，标出来的框是整张图；分类器看蓝不蓝。"""

    FACE, BACK_OF_HEAD = (FACE_BLUE, 20, 250), (BACK_BLUE, 20, 250)  # BGR

    def setUp(self):
        super().setUp()
        self.ready()
        data = save_colour_model(self.temp / "m.onnx").read_bytes()
        self.ok(self.client.post(f"{self.url}/models", params={"name": "best.onnx"}, content=data), 201)
        self.key = self.batch("要标的")
        self.face, self.back, self.small = (
            self.add_flat(colour, size) for colour, size in
            ((self.FACE, (160, 120)), (self.BACK_OF_HEAD, (160, 120)), (self.BACK_OF_HEAD, (160, 79)))
        )

    def add_flat(self, colour: tuple[int, int, int], size: tuple[int, int]) -> str:
        pixels = np.full((size[1], size[0], 3), colour, np.uint8)
        self.tag += 1
        pixels[0, 0, 1] = self.tag  # 每张图的内容都不一样；检测和分类都不看绿
        return self.ok(self.upload(self.key, f"f{self.tag}.png", png(pixels)), 201)["name"]

    def choices(self, class_map: dict[str, int] | None = None) -> dict:
        return {"model": "best", "confidence": 0.5, "class_map": class_map or {"red": HEAD}}

    def run_model(self, class_map: dict[str, int] | None = None) -> str:
        body = self.choices(class_map) | {"batches": [self.key]}
        return self.finish(self.ok(self.client.post(f"{self.url}/auto-label", json=body), 202))

    def labelled(self) -> dict[str, list[int]]:
        return {
            name: [item["class_id"] for item in self.annotation(self.key, name)["boxes"]]
            for name in (self.face, self.back, self.small)
        }

    def detected(self, name: str) -> list[dict]:
        return self.ok(self.client.post(f"{self.url}/images/{self.key}/{name}/detect", json=self.choices()))["boxes"]

    def test_a_whole_batch(self):
        self.assertEqual(self.run_model(), "看了 3 张，在 3 张里标出 3 个框，分类器挑出 1 个「后脑勺」，等你确认")
        self.assertEqual(self.labelled(), {self.face: [HEAD], self.back: [BACK], self.small: [HEAD]})  # 小的不判
        found = self.annotation(self.key, self.back)
        self.assertEqual(found["status"], "suggested")
        self.change(enabled=False)
        self.assertEqual(self.run_model(), "看了 3 张，在 3 张里标出 3 个框，等你确认")
        self.assertEqual(self.labelled(), {self.face: [HEAD], self.back: [HEAD], self.small: [HEAD]})
        self.assertEqual(self.annotation(self.key, self.back)["boxes"][0]["confidence"], found["boxes"][0]["confidence"])

    def test_one_image(self):
        self.assertEqual(
            [self.detected(name)[0]["class_id"] for name in (self.face, self.back, self.small)], [HEAD, BACK, HEAD]
        )
        self.change(enabled=False)
        self.assertEqual(self.detected(self.back)[0]["class_id"], HEAD)

    def test_what_a_person_decided_is_left_alone(self):
        self.ok(self.save(self.key, self.back, [box(HEAD)]))
        self.run_model()
        found = self.annotation(self.key, self.back)
        self.assertEqual((found["status"], [item["class_id"] for item in found["boxes"]]), ("done", [HEAD]))

    def test_the_threshold_and_the_smallest_side(self):
        self.change(threshold=1)  # 再有把握也不到
        self.run_model()
        self.assertEqual(self.labelled()[self.back], [HEAD])
        self.change(threshold=0.5)
        self.finish(self.ok(self.train(min_side=79), 202))
        self.assertEqual(self.detected(self.small)[0]["class_id"], BACK)  # 现在够大了

    def test_boxes_between_two_smallest_sides(self):
        """短边 90 的框：最小边 80 时训练用它、自动标注判它，换成 100 就都不管它。"""
        middle = self.add_flat(self.BACK_OF_HEAD, (160, 90))
        self.assertEqual(self.detected(middle)[0]["class_id"], BACK)
        detail = self.fails(self.train(min_side=100), 422, "TOO_FEW_BOXES")  # 训练用的框都是 90 的
        self.assertIn("一共 30 个，其中短边不小于 100 像素的 0 个", detail)
        self.assertEqual(self.detected(middle)[0]["class_id"], BACK)  # 没训练成，还是原来的 80
        key = self.batch("大的")
        for _ in range(10):
            self.add_sheet(key, [FACE_BLUE, BACK_BLUE] * 3, side=100)
        self.finish(self.ok(self.train(min_side=100), 202))
        self.assertEqual(self.classifiers()[0]["training"]["train_boxes"], {"base": 24, "picked": 24})  # 只有新加的
        self.assertEqual(self.detected(middle)[0]["class_id"], HEAD)

    def test_a_model_that_tells_the_two_apart_itself(self):
        """同一个头，模型既说是人头又说是后脑勺：分类器定下来以后只留一个框。"""
        self.assertIn("标出 4 个框，分类器挑出 1 个", self.run_model({"red": HEAD, "blue": BACK}))
        self.assertEqual(self.labelled(), {self.face: [HEAD], self.back: [BACK], self.small: [HEAD, BACK]})  # 小的没判
        self.run_model({"red": BACK})  # 模型都说是后脑勺，也要改得回人头
        self.assertEqual(self.labelled(), {self.face: [HEAD], self.back: [BACK], self.small: [BACK]})

    def test_a_model_for_other_classes_has_nothing_to_do_with_it(self):
        self.assertEqual(self.run_model({"red": 0}), "看了 3 张，在 3 张里标出 3 个框，等你确认")
        self.assertEqual(self.labelled()[self.back], [0])

    def test_exactly_at_the_threshold_it_stays(self):
        halfway = self.add_flat((128, 20, 250), (160, 120))  # 把握正好 0.5
        self.assertEqual(self.detected(halfway)[0]["class_id"], HEAD)
        self.change(threshold=0.49)
        self.assertEqual(self.detected(halfway)[0]["class_id"], BACK)

    def while_running(self, action: Callable[[], None]) -> dict:
        """标到第一张的时候，人在页面上做了一件事。返回结束以后的任务。"""
        real, calls = OnnxDetector.detect, []

        def detect(detector, *args):
            if not calls:
                calls.append(action())
            return real(detector, *args)

        with mock.patch.object(OnnxDetector, "detect", detect):
            body = self.choices() | {"batches": [self.key]}
            return self.wait(self.ok(self.client.post(f"{self.url}/auto-label", json=body), 202))

    def test_a_person_labels_the_image_meanwhile(self):
        """人先存了，模型的不要，挑出来的也不算。"""
        ended = self.while_running(lambda: [
            self.ok(self.save(self.key, name, [box(HEAD)])) for name in (self.face, self.back)
        ])
        self.assertEqual(ended["result"], "看了 3 张，在 1 张里标出 1 个框，分类器挑出 0 个「后脑勺」，等你确认")
        self.assertEqual(self.labelled()[self.back], [HEAD])

    def test_the_picked_class_is_deleted_meanwhile(self):
        """标注里不能出现不存在的类别。"""
        others = next(item["batch"] for item in self.images() if item["batch"] != self.key)
        self.ok(self.client.delete(f"{self.url}/batches/{others}"), 204)  # 有框在用的类别删不掉
        ended = self.while_running(lambda: self.ok(self.client.delete(f"{self.url}/classes/{BACK}")))
        self.assertIn("有类别被删除了", ended["error"])

    def test_a_damaged_model_stops_the_job(self):
        (self.root / "classifiers" / "1-2_1.onnx").write_bytes(b"broken")
        body = self.choices() | {"batches": [self.key]}
        ended = self.wait(self.ok(self.client.post(f"{self.url}/auto-label", json=body), 202))
        self.assertIn("「人头 / 后脑勺」的模型文件坏了", ended["error"])


class DownloadTest(ClassifierCase):
    def download(self) -> zipfile.ZipFile:
        response = self.client.get(f"{self.url}/classifiers/1-2/download")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('filename="classifier_1-2.zip"', response.headers["content-disposition"])
        return zipfile.ZipFile(io.BytesIO(response.content))

    def test_the_zip(self):
        self.ok(self.create_classifier(), 201)
        message = self.fails(self.client.get(f"{self.url}/classifiers/1-2/download"), 409, "CLASSIFIER_UNUSABLE")
        self.assertIn("还没有训练", message)
        self.label_enough()
        self.finish(self.ok(self.train(min_side=64), 202))
        self.change(threshold=0.9)
        with self.download() as archive:
            self.assertEqual(sorted(archive.namelist()), ["model.json", "model.onnx"])
            self.assertEqual(archive.read("model.onnx"), (self.root / "classifiers" / "1-2_1.onnx").read_bytes())
            self.assertEqual(json.loads(archive.read("model.json").decode("utf-8")), {
                "format": "label_yolo.box_classifier", "version": 1, "kind": "small_cnn",
                "base_class": "人头", "picked_class": "后脑勺", "picked_output": 1, "threshold": 0.9, "min_side": 64,
                "crop_scale": 1.25, "input_size": 64, "input_color": "BGR", "input_range": [0, 255],
            })

    def test_the_example_in_the_readme(self):
        """照 README 里那段程序，拿下载的文件算，和这里算的一个数也不差。"""
        self.ready()
        folder = self.temp / "别的程序"
        with self.download() as archive:
            archive.extractall(folder)
        # 从左到右越来越蓝，再加上杂点：剪歪一个像素，算出来的就不一样
        pixels = np.random.default_rng(0).integers(0, 60, (240, 320, 3), np.uint8)
        pixels[..., 0] += np.linspace(30, 190, 320, dtype=np.uint8)
        (folder / "photo.jpg").write_bytes(cv2.imencode(".jpg", pixels)[1].tobytes())
        code = next(
            block for block in re.findall(r"```python\n(.*?)```", README.read_text("utf-8"), re.DOTALL)
            if "readNetFromONNX" in block
        )
        example, printed = {}, io.StringIO()
        with contextlib.chdir(folder), contextlib.redirect_stdout(printed):
            exec(compile(code, "README.md", "exec"), example)
        model = BoxModel((folder / "model.onnx").read_bytes())
        image = cv2.imdecode(np.fromfile(folder / "photo.jpg", np.uint8), cv2.IMREAD_COLOR)
        ours = lambda corners: model.certainties([cut(image, corners, scale=1.25, size=64)])[0]  # noqa: E731
        sure = ours(example["box"])
        self.assertEqual(printed.getvalue(), f"{'后脑勺' if sure > 0.5 else '人头'} {sure:.4f}\n")
        for corners in (
            (0, 0, 100, 90), (200.4, 130.7, 320, 240), (0, 0, 320, 240), (150.5, 100.25, 190.25, 130), (31, 40, 127, 121),
        ):
            with self.subTest(corners=corners):
                self.assertEqual(example["certainty"](image, *corners), ours(corners))


@unittest.skipUnless(CAN_TRAIN, "没装 PyTorch 或 onnx，不测真的训练")
class WholeWayTest(ClassifierCase):
    """从标好的图一直到自动标注用上，训练是真的。"""

    fake = False

    def test_stripes(self):
        """人头画成横条纹，后脑勺画成竖条纹：颜色都一样，只能看样子分。"""
        across = np.tile((np.arange(120) // 10 % 2 * 160 + 40).astype(np.uint8)[:, None, None], (1, 120, 3))
        key = self.batch()
        random = np.random.default_rng(0)
        for number in range(10):
            pixels = random.integers(90, 160, (300, 480, 3), np.uint8)
            boxes = []
            for place in range(6):
                left, top = place % 3 * 160 + 20, place // 3 * 150 + 15
                pixels[top : top + 120, left : left + 120] = across if place % 2 == 0 else across.transpose(1, 0, 2)
                boxes.append(box(BACK if place % 2 else HEAD, left / 480, top / 300, (left + 120) / 480, (top + 120) / 300))
            name = self.ok(self.upload(key, f"p{number}.png", png(pixels)), 201)["name"]
            self.ok(self.save(key, name, boxes))
        self.ok(self.create_classifier(), 201)
        self.assertIn("「人头」6 / 6（100.0%），「后脑勺」6 / 6（100.0%）", self.finish(self.ok(self.train(), 202), timeout=120))
        self.ok(self.client.post(
            f"{self.url}/models", params={"name": "best.onnx"}, content=save_colour_model(self.temp / "m.onnx").read_bytes()
        ), 201)
        self.assertEqual(
            [self.found(key, picture) for picture in (across, across.transpose(1, 0, 2))], [[HEAD], [BACK]]
        )

    def found(self, key: str, picture: np.ndarray) -> list[int]:
        """整张图就是一个框：模型标成人头，分类器再定。"""
        name = self.ok(self.upload(key, f"{picture[0].sum()}.png", png(picture)), 201)["name"]
        body = {"model": "best", "confidence": 0.2, "class_map": {"red": HEAD}}
        boxes = self.ok(self.client.post(f"{self.url}/images/{key}/{name}/detect", json=body))["boxes"]
        return [item["class_id"] for item in boxes]


if __name__ == "__main__":
    unittest.main()
