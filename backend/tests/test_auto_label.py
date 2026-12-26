"""模型标的只是建议：人确认之前不算数，人标过的绝不动。"""

import unittest

import cv2
import numpy as np

from tests.onnx_models import save_colour_model
from tests.support import AppCase, box

RED = (30, 20, 250)  # BGR


def flat(colour: tuple[int, int, int], shade: int = 0) -> bytes:
    """纯色的图，shade 让每张内容不一样。"""
    pixels = np.full((40, 80, 3), colour, np.uint8)
    pixels[0, 0] = shade
    return cv2.imencode(".png", pixels)[1].tobytes()


class AutoLabelTest(AppCase):
    def setUp(self):
        super().setUp()
        self.key = self.batch("红")
        self.names = [self.ok(self.upload(self.key, f"r{n}.png", flat(RED, n)), 201)["name"] for n in range(3)]

    def add_model(self, **options) -> dict:
        data = save_colour_model(self.temp / "m.onnx", **options).read_bytes()
        return self.ok(self.client.post(f"{self.url}/models", params={"name": "best.onnx"}, content=data), 201)

    def run_model(self, model: str = "best", class_map: dict | None = None, confidence: float = 0.5):
        body = {"model": model, "confidence": confidence, "class_map": class_map or {"red": 1}, "batches": [self.key]}
        return self.client.post(f"{self.url}/auto-label", json=body)

    def statuses(self) -> list[str]:
        return [image["status"] for image in self.images()]

    def test_both_kinds_of_output_give_the_same_boxes(self):
        for end_to_end in (False, True):
            with self.subTest(end_to_end=end_to_end):
                model = self.add_model(end_to_end=end_to_end)
                self.assertEqual(model["classes"], ["red", "green", "blue"])
                self.finish(self.ok(self.run_model(model["name"]), 202))
                found = self.annotation(self.key, self.names[0])
                self.assertEqual((found["status"], len(found["boxes"])), ("suggested", 1))
                only = found["boxes"][0]
                self.assertEqual((only["class_id"], only["x1"], only["y1"], only["x2"], only["y2"]), (1, 0, 0, 1, 1))
                # 图是 2:1 的，放进正方形的输入后一半是补的灰边：红色的平均值是 (250 + 114) / 2
                self.assertAlmostEqual(only["confidence"], (250 + 114) / 2 / 255, places=2)

    def test_what_a_person_decided_is_left_alone(self):
        self.add_model()
        self.ok(self.save(self.key, self.names[0], [box(0)]))
        self.ok(self.save(self.key, self.names[1], [], "skipped"))
        self.finish(self.ok(self.run_model(), 202))
        self.assertEqual(self.statuses(), ["done", "skipped", "suggested"])
        self.assertEqual(self.annotation(self.key, self.names[0])["boxes"][0]["class_id"], 0)

    def test_confirm_and_clear(self):
        self.add_model()
        self.finish(self.ok(self.run_model(), 202))
        batches = {"batches": [self.key]}
        self.ok(self.save(self.key, self.names[0], [box(0)]))
        self.assertEqual(self.ok(self.client.post(f"{self.url}/suggestions/clear", json=batches)), {"images": 2})
        self.assertEqual(self.statuses(), ["done", "pending", "pending"])
        self.finish(self.ok(self.run_model(), 202))
        self.assertEqual(self.ok(self.client.post(f"{self.url}/suggestions/confirm", json=batches)), {"images": 2})
        self.assertEqual(self.statuses(), ["done", "done", "done"])
        label = (self.root / "labels" / self.key / f"{self.names[1]}.txt").read_text("utf-8")
        self.assertEqual(len(label.split()), 5)  # 确认以后没有置信度那一列
        self.fails(self.run_model(), 422, "NOTHING_TO_LABEL")

    def test_one_image_on_request_writes_nothing(self):
        self.add_model(names={0: "人", 1: "green", 2: "blue"})
        url = f"{self.url}/images/{self.key}/{self.names[0]}/detect"
        found = self.ok(self.client.post(url, json={"model": "best", "confidence": 0.5}))  # 没选过对应：按同名对上
        self.assertEqual([(item["class_id"]) for item in found["boxes"]], [0])
        self.assertEqual(self.statuses(), ["pending"] * 3)
        chosen = {"model": "best", "confidence": 0.5, "class_map": {"人": 1}}
        self.assertEqual(self.ok(self.client.post(url, json=chosen))["boxes"][0]["class_id"], 1)

    def test_choosing_is_enough_to_be_remembered(self):
        """在自动标注页选好就算数，不用真的开始标：标注页按 A 用的也是它。"""
        self.add_model(names={0: "red", 1: "人", 2: "blue"})
        body = {"model": "best", "confidence": 0.3, "class_map": {"red": 1, "blue": None}}
        self.ok(self.client.put(f"{self.url}/auto-label", json=body), 204)
        self.assertEqual(self.ok(self.client.get(f"{self.url}/auto-label"))["choices"], body)
        self.assertEqual(self.statuses(), ["pending"] * 3)
        self.fails(self.client.put(f"{self.url}/auto-label", json=body | {"class_map": {"red": 9}}), 404, "CLASS_NOT_FOUND")
        self.fails(self.client.put(f"{self.url}/auto-label", json=body | {"model": "没有"}), 404, "MODEL_NOT_FOUND")

    def test_unwanted_classes_stay_out_even_with_the_same_name(self):
        self.add_model(names={0: "人", 1: "green", 2: "blue"})
        self.fails(self.client.post(
            f"{self.url}/images/{self.key}/{self.names[0]}/detect",
            json={"model": "best", "confidence": 0.5, "class_map": {"人": None}},
        ), 422, "CLASSES_NOT_MAPPED")
        self.finish(self.ok(self.run_model(class_map={"green": 1}), 202))  # 没写的「人」按同名对上
        self.assertEqual(self.annotation(self.key, self.names[0])["boxes"][0]["class_id"], 0)

    def test_a_class_removed_outside_is_not_offered_again(self):
        self.add_model()
        self.ok(self.client.put(f"{self.url}/auto-label", json={"model": "best", "confidence": 0.5, "class_map": {"red": 1}}), 204)
        (self.root / "classes.txt").write_text("人\n", "utf-8")  # 用别的工具改的，选过的对应还写着它
        choices = self.ok(self.client.get(f"{self.url}/auto-label"))["choices"]
        self.assertEqual(choices["class_map"], {})
        self.ok(self.client.put(f"{self.url}/auto-label", json=choices), 204)

    def test_the_last_choice_is_remembered(self):
        self.add_model()
        self.finish(self.ok(self.run_model(confidence=0.4), 202))
        choices = self.ok(self.client.get(f"{self.url}/auto-label"))["choices"]
        self.assertEqual(choices, {"model": "best", "confidence": 0.4, "class_map": {"red": 1}})
        self.ok(self.client.post(f"{self.url}/suggestions/clear", json={"batches": [self.key]}))
        self.ok(self.client.delete(f"{self.url}/classes/1"))
        self.assertEqual(self.ok(self.client.get(f"{self.url}/auto-label"))["choices"]["class_map"], {})

    def test_useless_models_are_refused_with_a_reason(self):
        send = lambda name, data: self.client.post(f"{self.url}/models", params={"name": name}, content=data)  # noqa: E731
        self.assertIn("yolo export", self.fails(send("best.pt", b"x"), 415, "UNSUPPORTED_FILE"))
        self.fails(send("坏.onnx", b"not a model"), 422, "MODEL_INVALID")
        segment = save_colour_model(self.temp / "s.onnx", metadata={"task": "segment"}).read_bytes()
        self.assertIn("segment", self.fails(send("分割.onnx", segment), 422, "MODEL_INVALID"))
        self.assertEqual(self.ok(self.client.get(f"{self.url}/auto-label"))["models"], [])
        self.assertEqual(list((self.root / ".cache" / "uploads").iterdir()), [])

    def test_deleting_a_model_that_was_just_used(self):
        self.add_model()
        self.ok(self.client.post(
            f"{self.url}/images/{self.key}/{self.names[0]}/detect",
            json={"model": "best", "confidence": 0.5, "class_map": {"red": 0}},
        ))
        self.ok(self.client.delete(f"{self.url}/models/best"), 204)
        self.fails(self.run_model(), 404, "MODEL_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
