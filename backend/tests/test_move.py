"""把图片挪到另一批：标注跟着走，停在哪一步都不丢、不被盖掉；图片名还是不重复，视频的帧不会又抽出来。"""

import contextlib
import dataclasses
import hashlib
import json
import shutil
import threading
import unittest
from collections.abc import Callable, Iterator
from unittest import mock

from app.core.enums import JobKind
from app.core.settings import ImportSettings
from app.repositories import images, labels
from app.repositories.images import frame_index
from app.workers.jobs import Job
from tests.support import AppCase, box, picture, video


class Killed(BaseException):
    """装作进程被杀：不是 OSError，善后的代码接不住它。"""


class MoveCase(AppCase):
    def setUp(self):
        super().setUp()
        self.runtime = self.client.app.state.runtime

    # -- 常用的几步 ----------------------------------------------------------------------------

    def move(self, key: str, names: list[str], to: str):
        body = {"images": [{"batch": key, "name": name} for name in names], "to": to}
        return self.client.post(f"{self.url}/images/move", json=body)

    def moved(self, key: str, names: list[str], to: str) -> int:
        return self.ok(self.move(key, names, to))["moved"]

    def one_of_each(self) -> tuple[str, list[str]]:
        """五张图，各停在一步：标好了、标好了但图里没有目标、画过框又跳过、待确认、没标。缩略图也都有了。"""
        key, names = self.add_images(5)
        self.ok(self.save(key, names[0], [box(0), box(1)]))
        self.ok(self.save(key, names[1], []))
        self.ok(self.save(key, names[2], [box(1)], "skipped"))
        self.ok(self.save(key, names[3], [box(1, confidence=0.7)], "suggested"))
        for name in names:
            self.assertEqual(self.client.get(f"{self.url}/images/{key}/{name}/thumb").status_code, 200)
        return key, names

    def state(self) -> dict[str, tuple]:
        """页面上看到的：每张图标到哪一步、有哪些框，不管在哪一批。"""
        found = self.images(classes=True)
        self.assertEqual(len({image["name"] for image in found}), len(found), "有两张同名的图")
        return {
            image["name"]: (
                image["status"], image["has_boxes"], image["class_ids"], self.annotation(image["batch"], image["name"]),
            )
            for image in found
        }

    def where(self) -> dict[str, str]:
        return {image["name"]: image["batch"] for image in self.images()}

    def files(self, folder: str, key: str) -> dict[str, bytes]:
        """这一批在这个文件夹里的文件：文件名 -> 内容。"""
        directory = self.root / folder / key
        return {path.name: path.read_bytes() for path in directory.iterdir()} if directory.is_dir() else {}

    def fail_at(self, module, function: str, times: int, error: BaseException):
        """让 module 里的这个函数在第几次被调用时出错，前面几次照常。"""
        real: Callable = getattr(module, function)
        left = iter(range(times - 1))

        def act(*args, **kwargs):
            if next(left, None) is None:
                raise error
            return real(*args, **kwargs)

        return mock.patch.object(module, function, act)

    def killed_while_moving(self, key: str, names: list[str], to: str) -> None:
        project = self.runtime.projects.get(self.project["id"])
        with self.assertRaises(Killed):
            self.runtime.catalog.move_images(project, [(key, name) for name in names], to)


class MoveTest(MoveCase):
    def test_everything_goes_along_exactly_as_it_was(self):
        key, names = self.one_of_each()
        pictures, labelled = self.files("images", key), self.files("labels", key)
        self.assertEqual(len(labelled), 5)  # 跳过的那张有两个文件，没标的没有
        thumbs, before = self.files(".cache/thumbs", key), self.state()
        to = self.batch("朝向")
        self.assertEqual(self.moved(key, names, to), 5)
        self.assertEqual(self.state(), before)
        self.assertEqual(set(self.where().values()), {to})
        for folder, content in (("images", pictures), ("labels", labelled), (".cache/thumbs", thumbs)):
            self.assertEqual(self.files(folder, to), content, folder)  # 一个字节都没变
            self.assertEqual(self.files(folder, key), {}, folder)
        batches = [batch["key"] for batch in self.ok(self.client.get(f"{self.url}/batches"))["batches"]]
        self.assertEqual(sorted(batches), sorted([key, to]))  # 挪空了的批次留着
        self.assertEqual(
            self.ok(self.client.get("/api/projects"))["projects"][0]["counts"],
            {"total": 5, "pending": 1, "suggested": 1, "done": 2, "skipped": 1},
        )

    def test_the_other_images_on_both_sides_stay_as_they_are(self):
        key, names = self.one_of_each()
        to, others = self.add_images(2, name="朝向", first_seed=50)
        self.ok(self.save(to, others[0], [box(1), box(1)]))
        before = self.state()
        self.assertEqual(self.moved(key, [names[0], names[4]], to), 2)
        self.assertEqual(self.state(), before)
        self.assertEqual({name for name, batch in self.where().items() if batch == to}, {names[0], names[4], *others})

    def test_from_several_batches_at_once_and_back_again(self):
        key, names = self.one_of_each()
        second, more = self.add_images(2, name="第二批", first_seed=50)
        self.ok(self.save(second, more[0], [box()]))
        to, before = self.batch("朝向"), self.state()
        refs = [{"batch": key, "name": names[0]}, {"batch": second, "name": more[0]}, {"batch": key, "name": names[3]}]
        moved = self.ok(self.client.post(f"{self.url}/images/move", json={"images": refs, "to": to}))
        self.assertEqual((moved, self.state()), ({"moved": 3}, before))
        self.assertEqual(self.moved(to, [names[0], names[3]], key), 2)
        self.assertEqual(self.moved(to, [more[0]], second), 1)
        self.assertEqual(self.state(), before)
        self.assertEqual((self.files("images", to), self.files("labels", to)), ({}, {}))

    def test_what_is_gone_or_already_there_is_left_out(self):
        key, names = self.one_of_each()
        before, content = self.state(), self.files("labels", key)
        self.assertEqual(self.moved(key, names, key), 0)  # 本来就在这一批
        self.assertEqual((self.state(), self.files("labels", key)), (before, content))
        to = self.batch("朝向")
        self.assertEqual(self.moved("早就删掉的一批", names, to), 0)
        self.assertEqual(self.moved(key, [names[0], "早就不在了", names[0]], to), 1)
        self.assertEqual(self.moved(key, names, to), 4)  # 有一张已经过去了
        self.assertEqual(self.moved(key, names, to), 0)  # 原样再来一次，什么也不变
        self.assertEqual((self.state(), self.files("labels", to)), (before, content))

    def test_the_target_must_be_there(self):
        key, names = self.one_of_each()
        self.fails(self.move(key, names, "没有这批"), 404, "BATCH_NOT_FOUND")
        self.fails(self.move(key, names, "../别处"), 422, "VALIDATION_ERROR")
        self.fails(self.move(key, [], key), 422, "VALIDATION_ERROR")
        self.assertEqual(set(self.where().values()), {key})

    def test_the_same_picture_again_is_known_where_it_is_now(self):
        key, names = self.add_images(3)
        to = self.batch("朝向")

        def upload_again(seed: int) -> None:
            again = self.ok(self.upload(self.batch("又传一次"), "换了名字.png", picture(seed)), 201)
            self.assertEqual(again, {"batch": to, "name": names[seed], "duplicate": True})

        self.moved(key, names[:1], to)  # 上传时已经列过一遍指纹
        upload_again(0)
        self.ok(self.client.post(f"{self.url}/images/delete", json={"images": [{"batch": key, "name": names[2]}]}))
        self.moved(key, names[1:2], to)  # 删过图片，指纹还没有重新列
        upload_again(0)
        upload_again(1)

    def test_the_old_address_takes_nothing_any_more(self):
        """别的窗口还开着这张图：保存会报错，不能在原来那批里悄悄冒出一份标注。"""
        key, names = self.one_of_each()
        version = self.annotation(key, names[0])["version"]
        to = self.batch("朝向")
        self.moved(key, names, to)
        self.assertIn("挪到别的批次", self.fails(self.save(key, names[0], [], version=version), 404, "IMAGE_NOT_FOUND"))
        self.fails(self.client.get(f"{self.url}/images/{key}/{names[0]}/annotation"), 404, "IMAGE_NOT_FOUND")
        self.assertEqual(self.files("labels", key), {})
        self.ok(self.save(to, names[0], [], version=version))  # 换成新的地址，手上那一版照样能存

    def test_exports_and_box_counts_go_by_the_new_batch(self):
        key, names = self.add_images(4)
        for name in names:
            self.ok(self.save(key, name, [box(0), box(1), box(1, x1=0)]))
        to = self.batch("朝向")
        self.ok(self.client.post(f"{self.url}/classifiers", json={"base_class": 0, "picked_class": 1}), 201)

        def counted() -> dict[str, tuple[int, int, int]]:
            found = self.ok(self.client.get(f"{self.url}/classifiers/0-1/boxes", params={"min_side": 8}))["batches"]
            return {
                item["batch"]: (item["base"]["total"], item["picked"]["total"], item["picked"]["large"])
                for item in found
            }

        self.assertEqual(counted(), {key: (4, 8, 8), to: (0, 0, 0)})
        self.moved(key, names[:3], to)
        with mock.patch.object(images, "open_file", side_effect=AssertionError("挪过的图片，宽高不用再读一遍")):
            self.assertEqual(counted(), {key: (1, 2, 2), to: (3, 6, 6)})
        body = {"batches": [to], "split": "tail", "val_ratio": 0.34}
        job = self.ok(self.client.post(f"{self.url}/exports", json=body), 202)
        self.assertEqual(self.finish(job), "训练 2 张，验证 1 张")
        exported = (self.root / "exports" / job["subject"] / "images").glob("*/*")
        self.assertEqual(sorted(path.stem for path in exported), names[:3])
        self.fails(self.client.post(f"{self.url}/exports", json={**body, "batches": [key]}), 422, "EXPORT_EMPTY")

    @contextlib.contextmanager
    def working_on(self, key: str) -> Iterator[None]:
        """这段时间里有个任务在用这一批。"""
        gate = threading.Event()
        job = self.runtime.jobs.submit(Job(
            kind=JobKind.EXPORT, project_id=self.project["id"], title="导出", subject="数据集",
            work=lambda job: "好了" if gate.wait(30) else "等太久了", batches=frozenset({key}),
        ))
        try:
            yield
        finally:
            gate.set()
            self.wait({"id": job.id, "title": job.title})

    def test_a_batch_in_use_is_not_touched(self):
        key, names = self.one_of_each()
        second, more = self.add_images(1, name="第二批", first_seed=50)
        to, before = self.batch("朝向"), self.state()
        body = {"images": [{"batch": second, "name": more[0]}, {"batch": key, "name": names[0]}], "to": to}
        for busy in (key, to):  # 要从里面挪出来的、要挪进去的
            with self.subTest(busy=busy), self.working_on(busy):
                detail = self.fails(self.client.post(f"{self.url}/images/move", json=body), 409, "BATCH_BUSY")
                self.assertIn("正在导出", detail)
                self.assertEqual(self.where()[more[0]], second)  # 不相干的那一批也没有先挪
        with self.runtime.jobs.hold(self.project["id"], [to]):  # 别的窗口正在往里挪
            self.fails(self.client.post(f"{self.url}/images/move", json=body), 409, "BATCH_BUSY")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.ok(self.client.post(f"{self.url}/images/move", json=body)), {"moved": 2})

    def test_nothing_new_can_start_while_images_are_moving(self):
        key, names = self.one_of_each()
        to, others = self.add_images(2, name="朝向", first_seed=50)
        for name in others:
            self.ok(self.save(to, name, [box()]))
        refused, real = [], images.move_file

        def try_to_export(source, target):
            for batch in (key, to):
                body = {"batches": [batch], "split": "tail", "val_ratio": 0.5}
                refused.append(self.client.post(f"{self.url}/exports", json=body).json()["error"])
            real(source, target)

        with mock.patch.object(images, "move_file", try_to_export):
            self.assertEqual(self.moved(key, names[:1], to), 1)
        self.assertEqual(refused, ["BATCH_BUSY", "BATCH_BUSY"])

    def test_a_list_read_meanwhile_has_every_image_once(self):
        """别的窗口正好在读列表：先看了要挪去的那一批，图还没到；再看原来那一批，图已经走了。

        两边都没看到的话，那个窗口会以为它没了，换到别的图上，正在标它的人没存上的改动就丢了。
        """
        to = self.batch("朝向")  # 先建的先看
        key, names = self.one_of_each()
        before, project = self.state(), self.runtime.projects.get(self.project["id"])
        read = lambda: sorted((entry.batch, entry.name) for entry in self.runtime.catalog.images(project))  # noqa: E731
        moved, real_list = [], images.ImagesRepository.list

        def move_meanwhile(repository, project, batch):
            if batch == key and not moved:
                moved.append(self.moved(key, names, to))
            return real_list(repository, project, batch)

        with mock.patch.object(images.ImagesRepository, "list", move_meanwhile):
            self.assertEqual(read(), [(to, name) for name in names])
        self.assertEqual((moved, self.state()), ([5], before))

        # 开始读的时候已经挪到一半了：等它挪完
        reading, found, real_move = [], [], images.move_file

        def read_meanwhile(source, target):
            real_move(source, target)
            if not reading:
                reading.append(threading.Thread(target=lambda: found.append(read())))
                reading[0].start()
                reading[0].join(0.2)
                self.assertTrue(reading[0].is_alive())

        with mock.patch.object(images, "move_file", read_meanwhile):
            self.assertEqual(self.moved(to, names, key), 5)
        reading[0].join()
        self.assertEqual(found, [[(key, name) for name in names]])

    def test_two_images_with_one_name_are_not_merged(self):
        """正常不会有。有人自己往文件夹里放过东西的话，说清楚，哪一张都不动。"""
        key, names = self.one_of_each()
        to = self.batch("朝向")
        shutil.copytree(self.root / "images" / key, self.root / "images" / to)
        (self.root / "labels" / to).mkdir()
        (self.root / "labels" / to / f"{names[0]}.txt").write_bytes(b"")
        before = {folder: (self.files(folder, key), self.files(folder, to)) for folder in ("images", "labels")}
        self.assertIn(names[0], self.fails(self.move(key, names, to), 409, "IMAGE_NAME_EXISTS"))
        self.assertEqual({folder: (self.files(folder, key), self.files(folder, to)) for folder in before}, before)


class InterruptedMoveTest(MoveCase):
    """每一步都可能停住。停在哪儿，每张图的标注都还和它在一起；再挪一次，两边都不剩多余的。"""

    def setUp(self):
        super().setUp()
        self.key, self.names = self.one_of_each()
        self.to = self.batch("朝向")
        self.before = self.state()
        self.labelled = self.files("labels", self.key)

    def try_again(self, moved: int) -> None:
        self.assertEqual(self.moved(self.key, self.names, self.to), moved)
        self.assertEqual(self.state(), self.before)
        self.assertEqual(set(self.where().values()), {self.to})
        self.assertEqual((self.files("labels", self.key), self.files("labels", self.to)), ({}, self.labelled))

    def test_an_image_that_cannot_be_moved(self):
        """比如第三张正被别的程序占着。"""
        with self.fail_at(images, "move_file", 3, PermissionError(13, "文件正被占用")):
            self.assertIn("文件正被占用", self.fails(self.move(self.key, self.names, self.to), 500, "STORAGE_ERROR"))
        self.assertEqual(self.state(), self.before)
        self.assertEqual([self.where()[name] for name in self.names], [self.to] * 2 + [self.key] * 3)
        self.assertEqual(set(self.files("labels", self.to)), {f"{name}.txt" for name in self.names[:2]})  # 没留下多余的
        self.try_again(3)

    def test_an_image_that_moved_although_an_error_came_back(self):
        """共享文件夹断了一下：图片已经过去了，回来的却是出错。那边的标注是算数的那一份，不能收走。"""
        real = images.move_file

        def act(source, target):
            real(source, target)
            raise OSError(64, "网络断了一下")

        with mock.patch.object(images, "move_file", act):
            self.fails(self.move(self.key, self.names, self.to), 500, "STORAGE_ERROR")
        self.assertEqual(self.state(), self.before)
        self.assertEqual([self.where()[name] for name in self.names], [self.to] + [self.key] * 4)
        again = self.ok(self.upload(self.batch("又传一次"), "换了名字.png", picture(0)), 201)
        self.assertEqual(again, {"batch": self.to, "name": self.names[0], "duplicate": True})
        self.try_again(4)

    def test_a_label_that_cannot_be_copied(self):
        """比如磁盘满了：第三张有两个标注文件，放好了一个，第二个放不下。"""
        with self.fail_at(labels, "copy_file", 4, OSError(28, "磁盘满了")):
            self.assertIn("磁盘满了", self.fails(self.move(self.key, self.names, self.to), 500, "STORAGE_ERROR"))
        self.assertEqual(self.state(), self.before)
        self.assertEqual([self.where()[name] for name in self.names], [self.to] * 2 + [self.key] * 3)
        self.assertEqual(set(self.files("labels", self.to)), {f"{name}.txt" for name in self.names[:2]})
        self.try_again(3)

    def test_an_old_label_that_cannot_be_deleted(self):
        with self.fail_at(labels, "remove_file", 1, PermissionError(13, "文件正被占用")):
            self.fails(self.move(self.key, self.names, self.to), 500, "STORAGE_ERROR")
        self.assertEqual(self.state(), self.before)  # 图片已经过去了，标注也在那边了
        self.assertEqual([self.where()[name] for name in self.names], [self.to] + [self.key] * 4)
        self.try_again(4)

    def test_killed_at_any_step(self):
        for module, function, times, already in (
            (labels, "copy_file", 1, 0),  # 第一张的标注还没放
            (images, "move_file", 1, 0),  # 第一张的标注放好了，图片还没动
            (labels, "remove_file", 1, 1),  # 第一张的图片过去了，旧标注还没删
            (labels, "copy_file", 4, 2),  # 第三张有两个标注文件，只放好了一个
            (labels, "remove_file", 8, 3),  # 第三张的旧标注删了一半
        ):
            with self.subTest(function=function, times=times):
                with self.fail_at(module, function, times, Killed()):
                    self.killed_while_moving(self.key, self.names, self.to)
                self.assertEqual(self.state(), self.before)
                self.try_again(5 - already)
                self.assertEqual(self.moved(self.to, self.names, self.key), 5)  # 放回去，再试下一种
                self.assertEqual(self.files("labels", self.key), self.labelled)

    def test_what_is_left_behind_never_replaces_newer_work(self):
        """停下以后人又接着标了，再挪一次：留下的是新标的。"""
        cleared, arrived, redone = self.names[:3]
        for name in (cleared, redone):  # 标注放过去了，图片还没动
            with self.fail_at(images, "move_file", 1, Killed()):
                self.killed_while_moving(self.key, [name], self.to)
        with self.fail_at(labels, "remove_file", 1, Killed()):  # 图片过去了，旧标注还没删
            self.killed_while_moving(self.key, [arrived], self.to)
        both = self.files("labels", self.key).keys() & self.files("labels", self.to).keys()
        self.assertEqual(both, {f"{cleared}.txt", f"{redone}.txt", f"{redone}.skip", f"{arrived}.txt"})
        self.ok(self.save(self.key, cleared, [], "pending"))  # 改回没标：那边还留着一份标好了的
        self.ok(self.save(self.key, redone, [box(1, x1=0)]))  # 不跳过了：那边还留着跳过的标记
        self.ok(self.save(self.to, arrived, [box(0, x2=0.9)]))  # 在新的地方改了：原来那批还留着改之前的
        now = self.state()
        self.assertEqual([now[name][0] for name in (cleared, arrived, redone)], ["pending", "done", "done"])
        self.assertEqual(self.moved(self.key, self.names, self.to), 4)
        self.assertEqual(self.state(), now)
        self.assertEqual(self.files("labels", self.key), {})
        self.assertEqual(
            set(self.files("labels", self.to)), {f"{arrived}.txt", f"{redone}.txt", f"{self.names[3]}.auto"},
        )

    def test_what_was_cleared_after_it_arrived_does_not_come_back(self):
        """图片过去了，旧标注没删成；人在那边把它改回没标。再挪一次、再挪回去，旧标注都不能又冒出来。"""
        name = self.names[0]
        with self.fail_at(labels, "remove_file", 1, Killed()):
            self.killed_while_moving(self.key, [name], self.to)
        self.ok(self.save(self.to, name, [], "pending"))
        now = self.state()
        self.assertEqual(now[name][0], "pending")
        self.assertEqual(self.moved(self.key, self.names, self.to), 4)
        self.assertEqual(self.state(), now)
        self.assertEqual(set(self.files("labels", self.key)), {f"{name}.txt"})  # 说不准还要不要，留着没动
        self.assertEqual(self.moved(self.to, self.names, self.key), 5)
        self.assertEqual(self.state(), now)
        self.assertNotIn(f"{name}.txt", self.files("labels", self.key))

    def test_a_disk_without_hard_links(self):
        """有的 U 盘、共享文件夹做不了硬链接：老实复制，结果一样。"""
        with mock.patch("app.repositories.files.os.link", side_effect=PermissionError(1, "这个盘不支持")) as link:
            self.try_again(5)
        self.assertEqual(link.call_count, len(self.labelled))


class MovedFramesTest(MoveCase):
    imports = dataclasses.replace(ImportSettings(), max_frames_per_video=20)

    def setUp(self):
        super().setUp()
        self.data = video(self.temp / "v.mp4")  # 5 秒，每秒 10 帧
        self.key, result = self.send()
        self.assertEqual(result, "新增 5 帧")
        self.to = self.batch("朝向")

    def send(self, *, name: str = "厨房 01.mp4", interval: float = 1.0) -> tuple[str, str]:
        """上传，等它抽完，返回放在哪一批、结果说明。"""
        params = {"name": name, "interval_seconds": interval}
        sent = self.ok(self.client.post(f"{self.url}/videos", params=params, content=self.data), 202)
        return sent["batch"], self.finish(sent["job"])

    def frames(self) -> dict[int, str]:
        """第几帧 -> 在哪一批。同一帧绝不能有两张。"""
        found = [(int(name[-6:]), batch) for name, batch in self.where().items()]
        self.assertEqual(len(dict(found)), len(found), "同一帧抽了两张")
        return dict(found)

    def names(self, *indexes: int) -> list[str]:
        return [f"{self.key}_{index:06d}" for index in indexes]

    def delete(self, key: str, names: list[str]) -> None:
        body = {"images": [{"batch": key, "name": name} for name in names]}
        self.ok(self.client.post(f"{self.url}/images/delete", json=body))

    def test_they_are_not_extracted_again(self):
        self.ok(self.save(self.key, self.names(10)[0], [box()]))
        self.assertEqual(self.moved(self.key, self.names(10, 30), self.to), 2)
        self.assertEqual(self.send(), (self.key, "新增 0 帧，另外 2 帧已经在别的批次里，没有再抽"))
        self.assertEqual(self.send(interval=0.5), (self.key, "新增 5 帧，另外 2 帧已经在别的批次里，没有再抽"))
        frames = self.frames()
        self.assertEqual(sorted(frames), list(range(0, 50, 5)))
        self.assertEqual({index for index, batch in frames.items() if batch == self.to}, {10, 30})
        self.assertEqual(len(self.annotation(self.to, self.names(10)[0])["boxes"]), 1)
        self.delete(self.to, self.names(10))  # 在那边删掉，也是删掉了
        self.assertEqual(self.send(interval=0.5)[1], "新增 0 帧，另外 1 帧已经在别的批次里，没有再抽")
        self.assertNotIn(10, self.frames())

    def test_they_still_count_after_the_video_batch_is_deleted(self):
        self.moved(self.key, self.names(10, 30), self.to)
        for name in ("厨房 01.mp4", "改了名.mp4"):  # 批次的 key 一次和以前一样，一次不一样
            with self.subTest(name=name):
                batches = self.ok(self.client.get(f"{self.url}/batches"))["batches"]
                video_batch = next(batch["key"] for batch in batches if batch["video"])
                self.ok(self.client.delete(f"{self.url}/batches/{video_batch}"), 204)
                key, result = self.send(name=name)
                self.assertEqual(result, "新增 3 帧，另外 2 帧已经在别的批次里，没有再抽")
                self.assertEqual(self.frames(), {0: key, 10: self.to, 20: key, 30: self.to, 40: key})
        self.assertNotEqual(key, self.key)
        self.moved(self.to, self.names(10), key)  # 挪进新的这一批，再删掉、再上传
        self.delete(key, self.names(10))
        self.delete(self.to, self.names(30))
        self.assertEqual(self.send(), (key, "新增 0 帧"))
        self.assertEqual(sorted(self.frames()), [0, 20, 40])

    def test_moved_back_they_are_like_before(self):
        self.moved(self.key, self.names(10, 30), self.to)
        self.moved(self.to, self.names(10, 30), self.key)
        self.assertEqual(self.send(interval=0.5), (self.key, "新增 5 帧"))
        self.assertEqual(set(self.frames().values()), {self.key})
        self.delete(self.key, self.names(30))
        self.assertEqual(self.send(interval=0.5), (self.key, "新增 0 帧"))
        self.assertNotIn(30, self.frames())

    def test_killed_after_a_frame_has_moved(self):
        """挪之前就记下来了：哪怕没做完，帧在那边又被删掉，也不会抽回来。"""
        with self.fail_at(labels, "remove_file", 1, Killed()):
            self.killed_while_moving(self.key, self.names(10, 30), self.to)
        self.assertEqual(self.frames()[10], self.to)
        self.delete(self.to, self.names(10))
        record = json.loads((self.root / "batches" / f"{self.key}.json").read_text("utf-8"))
        self.assertEqual(record["video"]["deleted_frames"], [10, 30])
        self.assertEqual(self.send(), (self.key, "新增 0 帧"))
        self.assertEqual(sorted(self.frames()), [0, 20, 30, 40])

    def test_which_names_are_frames_of_this_video(self):
        sha256 = hashlib.sha256(self.data).hexdigest()
        for name, index in {
            f"厨房_01_{sha256[:8]}_000010": 10,
            f"别的名字_{sha256[:8]}_1234567": 1234567,
            "厨房_01_00000000_000010": None,  # 别的视频
            f"厨房_01_{sha256[:8]}_123456789012": None,  # 上传的图片，最后是 12 位内容指纹，碰巧全是数字
            f"厨房_01_{sha256[:8]}_000010_0123456789ab": None,  # 导出的帧又当成图片传上来
            f"{sha256[:8]}_000010": None,
        }.items():
            with self.subTest(name=name):
                self.assertEqual(frame_index(name, sha256), index)


if __name__ == "__main__":
    unittest.main()
