"""导出的是能直接训练的 YOLO 数据集，而且只有人确认过的。"""

import io
import json
import threading
import unittest
import zipfile
from datetime import datetime
from unittest import mock

import yaml

from app.core.enums import SplitMode
from app.core.errors import AppError
from app.services.export_dataset import ExportDataset, split_images
from app.workers.jobs import JobManager
from tests.support import AppCase, box, picture


class ExportTest(AppCase):
    def setUp(self):
        super().setUp()
        self.key, self.names = self.add_images(6)
        for index, name in enumerate(self.names[:4]):
            self.ok(self.save(self.key, name, [box(index % 2)] if index else []))
        self.ok(self.save(self.key, self.names[4], [box()], "skipped"))
        # names[5] 没标

    def export(self, split: str = "tail", ratio: float = 0.25, batches=None, **more):
        body = {"batches": batches or [self.key], "split": split, "val_ratio": ratio, **more}
        return self.client.post(f"{self.url}/exports", json=body)

    def exported(self, **more) -> dict:
        """导出一次，看完里面有什么就删掉。"""
        name = self.ok(self.export(**more), 202)["subject"]
        self.finish(self.ok(self.client.get(f"{self.url}/jobs"))["jobs"][0])
        folder = self.root / "exports" / name
        seen = {
            "listed": self.ok(self.client.get(f"{self.url}/exports"))["exports"][0],
            "summary": json.loads((folder / "summary.json").read_text("utf-8")),
            "data": yaml.safe_load((folder / "data.yaml").read_text("utf-8")),
            "classes": (folder / "classes.txt").read_text("utf-8"),
            "labels": {
                path.stem: [line.split() for line in path.read_text("ascii").splitlines()]
                for path in (folder / "labels").glob("*/*.txt")
            },
        }
        self.ok(self.client.delete(f"{self.url}/exports/{name}"), 204)
        return seen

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

    def test_one_class_merged_into_another(self):
        """0 人、1 人头、2 帽子、3 车：把人头并进车，帽子并进人，剩下的编号往前挪。"""
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["帽子", "车"]}), 201)
        self.ok(self.save(self.key, self.names[0], [box(0), box(1), box(2, x1=0), box(3)]))
        merged = self.exported(merge_classes={"1": 3, "2": 0})
        self.assertEqual(merged["data"], {"train": "images/train", "val": "images/val", "names": {0: "人", 1: "车"}})
        self.assertEqual(merged["classes"], "人\n车\n")
        self.assertEqual((merged["summary"]["classes"], merged["summary"]["train"]["boxes"]), (["人", "车"], {"0": 3, "1": 3}))
        self.assertEqual(merged["listed"]["merged"], {"人头": "车", "帽子": "人"})
        plain = self.exported()
        name = self.names[0]
        self.assertEqual([line[0] for line in plain["labels"][name]], ["0", "1", "2", "3"])
        self.assertEqual([line[0] for line in merged["labels"][name]], ["0", "1", "0", "1"])
        self.assertEqual([line[1:] for line in merged["labels"][name]], [line[1:] for line in plain["labels"][name]])  # 框没动
        self.assertEqual(self.annotation(self.key, name)["boxes"][1]["class_id"], 1)  # 项目里的也没动

    def test_without_merging_nothing_is_new(self):
        """不合并的时候，导出来的和有这个功能以前一样。"""
        for more in ({}, {"merge_classes": {}}):
            seen = self.exported(**more)
            self.assertEqual(list(seen["summary"]), ["name", "created_at", "split", "val_ratio", "classes", "train", "val"])
            self.assertEqual((seen["classes"], seen["summary"]["train"]["boxes"]), ("人\n人头\n", {"0": 1, "1": 1}))
            self.assertEqual(seen["listed"]["merged"], {})

    def test_merges_that_make_no_sense(self):
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["帽子"]}), 201)
        for merge, status, code in (
            ({"1": 1}, 422, "MERGE_INVALID"), ({"2": 1, "1": 0}, 422, "MERGE_INVALID"),
            ({"0": 1, "1": 0}, 422, "MERGE_INVALID"),
            ({"3": 0}, 404, "CLASS_NOT_FOUND"), ({"0": 3}, 404, "CLASS_NOT_FOUND"), ({"-1": 0}, 422, "VALIDATION_ERROR"),
        ):
            with self.subTest(merge=merge):
                self.fails(self.export(merge_classes=merge), status, code)
        self.assertIn("不能并进它自己", self.fails(self.export(merge_classes={"1": 1}), 422, "MERGE_INVALID"))
        self.assertEqual(self.ok(self.client.get(f"{self.url}/exports"))["exports"], [])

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
        (self.root / "exports" / name / "labels" / "train.cache").write_bytes(b"x")  # 在服务器上训练过
        response = self.client.get(f"{self.url}/exports/{name}/download")
        self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn(f"{name}/data.yaml", archive.namelist())
            self.assertNotIn(f"{name}/summary.json", archive.namelist())
            self.assertNotIn(f"{name}/labels/train.cache", archive.namelist())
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


class SameSecondTest(AppCase):
    """导出的名字精确到秒，这里把时间停住：几次导出都落在同一秒里。"""

    NAME = "行人_检测_20261229_010203"

    def setUp(self):
        super().setUp()
        clock = mock.patch("app.services.export_dataset.datetime")
        clock.start().now.return_value = datetime(2026, 12, 29, 1, 2, 3)
        self.addCleanup(clock.stop)
        # 同一批图片正在导出时不能再交一次（BATCH_BUSY），所以各用各的批次
        self.batches: dict[str, list[str]] = {}
        for number in range(3):
            key, names = self.add_images(2, name=f"第{number}批", first_seed=number * 10)
            for name in names:
                self.ok(self.save(key, name, [box()]))
            self.batches[key] = names

    def export(self, key: str) -> dict:
        body = {"batches": [key], "split": "tail", "val_ratio": 0.5}
        return self.ok(self.client.post(f"{self.url}/exports", json=body), 202)

    def folders(self) -> list[str]:
        """连没写完的也算。"""
        return sorted(path.name for path in (self.root / "exports").iterdir())

    def check_whole(self, name: str, key: str) -> None:
        """这一份是完整的，里面正好是这一批的图片。"""
        folder = self.root / "exports" / name
        self.assertEqual(
            {path.name for path in folder.iterdir()}, {"images", "labels", "data.yaml", "classes.txt", "summary.json"}
        )
        for kind in ("images", "labels"):
            self.assertEqual(sorted(path.stem for path in (folder / kind).glob("*/*")), sorted(self.batches[key]))
        self.assertEqual(json.loads((folder / "summary.json").read_text("utf-8"))["name"], name)

    def test_each_gets_its_own_name(self):
        """正在写的、还在排队的、已经导出好的，都算有这个名字了。"""
        first, second, third = self.batches
        writing, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)
        link = ExportDataset._link

        def wait_at_the_gate(source, target):
            writing.set()
            gate.wait(30)
            link(source, target)

        with mock.patch.object(ExportDataset, "_link", staticmethod(wait_at_the_gate)):
            jobs = [self.export(first)]
            self.assertTrue(writing.wait(30))
            jobs += [self.export(second), self.export(third)]
            self.assertEqual(self.folders(), [f".{self.NAME}.tmp"])  # 第一个正写着，后面两个还没开始
            gate.set()
            for job in jobs:
                self.finish(job)
        self.assertEqual([job["subject"] for job in jobs], [self.NAME, f"{self.NAME}_2", f"{self.NAME}_3"])
        self.assertEqual(self.folders(), [self.NAME, f"{self.NAME}_2", f"{self.NAME}_3"])
        for job, key in zip(jobs, self.batches):
            self.check_whole(job["subject"], key)

        fourth = self.export(first)
        self.finish(fourth)
        self.assertEqual(fourth["subject"], f"{self.NAME}_4")
        # 删掉的那个名字空出来了，下一次就用它
        for name in (f"{self.NAME}_2", self.NAME):
            self.ok(self.client.delete(f"{self.url}/exports/{name}"), 204)
            again = self.export(third)
            self.finish(again)
            self.assertEqual(again["subject"], name)
            self.check_whole(name, third)
        self.check_whole(f"{self.NAME}_3", third)

    def test_two_requests_at_once(self):
        """一个刚起好名字、任务还没交上去，另一个正好进来：不能起成同一个。"""
        first, second, _ = self.batches
        submit = JobManager.submit
        late: list[dict] = []
        other = threading.Thread(target=lambda: late.append(self.export(second)))

        def let_the_other_in(jobs, job, **more):
            if other.ident is None:
                other.start()
                other.join(0.5)  # 没拦住它的话，这时它已经交上去了
            return submit(jobs, job, **more)

        with mock.patch.object(JobManager, "submit", let_the_other_in):
            early = self.export(first)
            other.join(30)
        self.assertEqual([early["subject"], late[0]["subject"]], [self.NAME, f"{self.NAME}_2"])
        for job, key in ((early, first), (late[0], second)):
            self.finish(job)
            self.check_whole(job["subject"], key)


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
