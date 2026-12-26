"""导出的是能直接训练的 YOLO 数据集，而且只有人确认过的。"""

import io
import unittest
import zipfile

import yaml

from app.core.enums import SplitMode
from app.core.errors import AppError
from app.services.export_dataset import split_images
from tests.support import AppCase, box, picture


class ExportTest(AppCase):
    def setUp(self):
        super().setUp()
        self.key, self.names = self.add_images(6)
        for index, name in enumerate(self.names[:4]):
            self.ok(self.save(self.key, name, [box(index % 2)] if index else []))
        self.ok(self.save(self.key, self.names[4], [box()], "skipped"))
        # names[5] 没标

    def export(self, split: str = "tail", ratio: float = 0.25, batches=None):
        body = {"batches": batches or [self.key], "split": split, "val_ratio": ratio}
        return self.client.post(f"{self.url}/exports", json=body)

    def test_a_complete_dataset(self):
        self.assertEqual(self.finish(self.ok(self.export(), 202)), "训练 3 张，验证 1 张")
        summary = self.ok(self.client.get(f"{self.url}/exports"))["exports"][0]
        folder = self.root / "exports" / summary["name"]
        self.assertEqual(summary["path"], str(folder))
        data = yaml.safe_load((folder / "data.yaml").read_text("utf-8"))
        self.assertEqual(data, {"train": "images/train", "val": "images/val", "names": {0: "人", 1: "人头"}})
        self.assertEqual((folder / "classes.txt").read_text("utf-8"), "人\n人头\n")
        exported = {
            subset: sorted(path.stem for path in (folder / "images" / subset).iterdir()) for subset in ("train", "val")
        }
        self.assertEqual(exported, {"train": self.names[:3], "val": self.names[3:4]})  # 没标的、跳过的都不在
        for subset, names in exported.items():
            self.assertEqual(sorted(path.stem for path in (folder / "labels" / subset).iterdir()), names)
        self.assertEqual((folder / "images" / "train" / f"{self.names[0]}.png").read_bytes(), picture(0))
        self.assertEqual(summary["train"], {"images": 3, "backgrounds": 1, "boxes": {"0": 1, "1": 1}})

    def test_an_export_does_not_change_afterwards(self):
        self.finish(self.ok(self.export(), 202))
        name = self.ok(self.client.get(f"{self.url}/exports"))["exports"][0]["name"]
        label = self.root / "exports" / name / "labels" / "train" / f"{self.names[1]}.txt"
        before = label.read_bytes()
        self.ok(self.save(self.key, self.names[1], [box(0), box(0), box(0)]))
        self.assertEqual(label.read_bytes(), before)
        self.ok(self.client.delete(f"{self.url}/batches/{self.key}"), 204)
        self.assertEqual((label.parents[2] / "images" / "train" / f"{self.names[1]}.png").read_bytes(), picture(1))

    def test_the_zip_holds_the_same_files(self):
        self.finish(self.ok(self.export(), 202))
        name = self.ok(self.client.get(f"{self.url}/exports"))["exports"][0]["name"]
        response = self.client.get(f"{self.url}/exports/{name}/download")
        self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn(f"{name}/data.yaml", archive.namelist())
            self.assertNotIn(f"{name}/summary.json", archive.namelist())
            self.assertEqual(archive.read(f"{name}/images/train/{self.names[0]}.png"), picture(0))
        self.ok(self.client.delete(f"{self.url}/exports/{name}"), 204)
        self.assertEqual(self.ok(self.client.get(f"{self.url}/exports"))["exports"], [])
        self.assertEqual(len(self.images()), 6)  # 项目里的图片没动

    def test_nothing_to_export(self):
        other, _ = self.add_images(2, name="没标的", first_seed=50)
        self.fails(self.export(batches=[other]), 422, "EXPORT_EMPTY")
        self.fails(self.export("batch"), 422, "EXPORT_EMPTY")  # 只有一批，没法按批次分

    def test_a_failed_export_leaves_nothing(self):
        label = self.root / "labels" / self.key / f"{self.names[1]}.txt"
        label.write_text("9 0.5 0.5 0.1 0.1\n", "utf-8")  # 项目没有的类别
        self.assertIn("类别编号 9", self.wait(self.ok(self.export(), 202))["error"])
        self.assertEqual(list((self.root / "exports").iterdir()), [])


class SplitTest(unittest.TestCase):
    batches = [list(range(0, 10)), list(range(10, 14)), list(range(14, 34))]

    def test_every_image_goes_to_exactly_one_side(self):
        for mode in SplitMode:
            for ratio in (0.01, 0.2, 0.5):
                with self.subTest(mode=mode, ratio=ratio):
                    train, val = split_images(self.batches, mode, ratio)
                    self.assertTrue(train and val)
                    self.assertEqual(sorted(train + val), list(range(34)))
                    self.assertEqual(split_images(self.batches, mode, ratio), (train, val))  # 每次分得一样

    def test_neighbours_stay_together(self):
        self.assertEqual(split_images(self.batches[:1], SplitMode.TAIL, 0.2)[1], [8, 9])
        _, val = split_images(self.batches, SplitMode.BATCH, 0.2)
        self.assertIn(val, self.batches)

    def test_tiny_projects(self):
        for mode in SplitMode:  # 两批各一张：一边一张，谁在哪边都行
            train, val = split_images([[1], [2]], mode, 0.5)
            self.assertEqual((len(train), len(val), sorted(train + val)), (1, 1, [1, 2]))
        with self.assertRaises(AppError):
            split_images([[1]], SplitMode.RANDOM, 0.2)


if __name__ == "__main__":
    unittest.main()
