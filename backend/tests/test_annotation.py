"""标注存成什么样；绝不能悄悄盖掉别人的改动。"""

import unittest

from app.core.enums import ImageStatus
from app.repositories.labels import Box, format_label, parse_label
from tests.support import AppCase, box


class AnnotationTest(AppCase):
    def setUp(self):
        super().setUp()
        self.key, self.names = self.add_images(3)
        self.name = self.names[0]
        self.label = self.root / "labels" / self.key / f"{self.name}.txt"

    def test_the_file_is_standard_yolo(self):
        saved = self.ok(self.save(self.key, self.name, [box(1, 0.1, 0.2, 0.5, 0.6), box(0, 0, 0, 1, 1)]))
        self.assertEqual(self.label.read_text("utf-8"), "1 0.300000 0.400000 0.400000 0.400000\n0 0.500000 0.500000 1.000000 1.000000\n")
        self.assertEqual(self.annotation(self.key, self.name), saved)

    def test_empty_file_means_nothing_there(self):
        self.assertEqual(self.annotation(self.key, self.name)["status"], "pending")
        self.ok(self.save(self.key, self.name, []))
        self.assertEqual(self.label.read_bytes(), b"")
        self.assertEqual((self.images()[0]["status"], self.images()[0]["has_boxes"]), ("done", False))
        self.ok(self.save(self.key, self.name, [], "pending"))
        self.assertFalse(self.label.exists())

    def test_skipping_keeps_the_boxes(self):
        self.ok(self.save(self.key, self.name, [box()]))
        skipped = self.ok(self.save(self.key, self.name, [box()], "skipped"))
        self.assertEqual((skipped["status"], len(skipped["boxes"])), ("skipped", 1))
        self.assertEqual(self.ok(self.save(self.key, self.name, skipped["boxes"]))["status"], "done")
        self.assertFalse(self.label.with_suffix(".skip").exists())

    def test_two_windows_cannot_overwrite_each_other(self):
        old = self.annotation(self.key, self.name)["version"]
        self.ok(self.save(self.key, self.name, [box(0)]))
        self.fails(self.save(self.key, self.name, [box(1)], version=old), 409, "ANNOTATION_CONFLICT")
        self.assertEqual(self.annotation(self.key, self.name)["boxes"][0]["class_id"], 0)

    def test_saving_the_same_again_is_not_a_conflict(self):
        """上一次写成了，回应却在断网时丢了：页面会拿着旧的版本再存一遍。"""
        for boxes, status in (([box(0)], "done"), ([box(0)], "skipped"), ([], "skipped"), ([], "done")):
            with self.subTest(status=status, boxes=len(boxes)):
                old = self.annotation(self.key, self.name)["version"]
                first = self.ok(self.save(self.key, self.name, boxes, status, version=old))
                again = self.ok(self.save(self.key, self.name, boxes, status, version=old))
                self.assertEqual((again["version"], again["status"]), (first["version"], status))

    def test_a_label_changed_by_another_tool(self):
        version = self.ok(self.save(self.key, self.name, [box()]))["version"]
        self.label.write_text("1 0.5 0.5 0.1 0.1\n", "utf-8")
        self.assertEqual(self.annotation(self.key, self.name)["boxes"][0]["class_id"], 1)
        self.fails(self.save(self.key, self.name, [], version=version), 409, "ANNOTATION_CONFLICT")

    def test_a_label_nobody_understands_is_never_overwritten(self):
        self.label.parent.mkdir(parents=True, exist_ok=True)
        self.label.write_text("0 0.5 0.5 0.1\n", "utf-8")
        url = f"{self.url}/images/{self.key}/{self.name}/annotation"
        self.assertIn("第 1 行", self.fails(self.client.get(url), 409, "LABEL_FILE_INVALID"))
        self.assertEqual(len(self.images(classes=True)), 3)  # 列表照样打得开

    def test_wrong_boxes_are_refused(self):
        self.fails(self.save(self.key, self.name, [box(7)]), 404, "CLASS_NOT_FOUND")
        self.fails(self.save(self.key, self.name, [box(0, 0.5, 0.5, 0.4, 0.6)]), 422, "VALIDATION_ERROR")
        self.fails(self.save(self.key, self.name, [box()], "pending"), 422, "VALIDATION_ERROR")
        self.assertFalse(self.label.exists())

    def test_the_list_notices_changes_to_the_files(self):
        self.ok(self.save(self.key, self.name, [box(0)]))
        self.assertEqual(self.images(classes=True)[0]["class_ids"], [0])
        self.label.write_text("1 0.5 0.5 0.1 0.1\n0 0.5 0.5 0.1 0.1\n", "utf-8")
        self.assertEqual(self.images(classes=True)[0]["class_ids"], [0, 1])


class LabelFormatTest(unittest.TestCase):
    def test_what_is_written_reads_back_the_same(self):
        boxes = [Box(3, 0.123456, 0.2, 0.9, 0.999999), Box(0, 0, 0, 1, 1)]
        for written, read in zip(boxes, parse_label(format_label(boxes), "x"), strict=True):
            self.assertEqual(read.class_id, written.class_id)
            for side in ("x1", "y1", "x2", "y2"):
                self.assertAlmostEqual(getattr(read, side), getattr(written, side), places=5)

    def test_rounding_past_the_edge_is_forgiven(self):
        self.assertEqual(parse_label(b"0 0.5 0.5 1.004 1", "x"), [Box(0, 0, 0, 1, 1)])

    def test_status_values_are_the_contract_with_the_page(self):
        self.assertEqual([str(status) for status in ImageStatus], ["pending", "suggested", "done", "skipped"])


if __name__ == "__main__":
    unittest.main()
