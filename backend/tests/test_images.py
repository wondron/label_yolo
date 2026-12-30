"""图片、视频、文件夹怎么进来，怎么删掉。"""

import dataclasses
import io
import unittest

from PIL import Image, ImageOps

from app.clients.image_codec import upright
from app.core.settings import ImportSettings
from tests.support import AppCase, box, photo, picture, video


class UploadTest(AppCase):
    def test_same_content_is_kept_once(self):
        key, names = self.add_images(1)
        again = self.ok(self.upload(self.batch("第二批"), "换了名字.png", picture(0)), 201)
        self.assertEqual(again, {"batch": key, "name": names[0], "duplicate": True})
        self.assertEqual(len(self.images()), 1)

    def test_images_come_in_the_order_people_expect(self):
        key = self.batch()
        for index in (10, 2, 1):
            self.ok(self.upload(key, f"img{index}.png", picture(index)), 201)
        self.assertEqual([image["name"].split("_")[0] for image in self.images()], ["img1", "img2", "img10"])

    def test_bad_files_are_refused_one_by_one(self):
        key = self.batch()
        self.fails(self.upload(key, "坏.jpg", b"not a picture"), 422, "IMAGE_UNREADABLE")
        self.fails(self.upload(key, "文档.pdf", b"%PDF"), 415, "UNSUPPORTED_FILE")
        self.fails(self.upload(key, "空.png", b""), 400, "EMPTY_FILE")
        self.fails(self.upload("没有这批", "a.png", picture()), 404, "BATCH_NOT_FOUND")
        self.ok(self.upload(key, "好.png", picture()), 201)
        self.assertEqual(len(self.images()), 1)

    def test_an_untouched_image_is_stored_byte_for_byte(self):
        key, names = self.add_images(1)
        self.assertEqual(self.client.get(f"{self.url}/images/{key}/{names[0]}/file").content, picture(0))
        thumb = self.client.get(f"{self.url}/images/{key}/{names[0]}/thumb")
        self.assertEqual(Image.open(io.BytesIO(thumb.content)).size, (64, 48))

    def test_a_turned_photo_is_stored_upright(self):
        """手机、板子拍的照片靠旋转标记转正，有的训练程序不认它：存的时候就要转好。"""
        for orientation in range(1, 9):
            with self.subTest(orientation=orientation):
                data = photo(orientation)
                stored, suffix = upright(data, ".jpg", 95)
                expected = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
                actual = Image.open(io.BytesIO(stored))
                self.assertEqual(actual.size, expected.size)
                self.assertEqual(stored == data, orientation == 1)
                for point in ((5, 5), (actual.width - 5, 5), (5, actual.height - 5), (actual.width - 5, actual.height - 5)):
                    red, _, blue = actual.getpixel(point)
                    wanted_red, _, wanted_blue = expected.getpixel(point)
                    self.assertEqual(red > blue, wanted_red > wanted_blue, point)

    def test_a_jpeg_always_ends_properly(self):
        """结尾不是 FF D9 的 JPEG：看得见，也标得了，可是训练时 ultralytics 要另写一份，写不了就整张丢掉。"""
        whole = photo(1)
        note = b"\xff\xfe\x00\x06\xff\xd9\0\0"  # 一段注释，里面正好有 FF D9：缩略图里也会有
        noted = whole[:2] + note + whole[2:]
        for title, data, expected in (
            ("规整的", whole, whole),
            ("后面多了东西", whole + b"\0extra", whole),
            ("多的东西里也有 FF D9", whole + b"\0\xff\xd9extra", whole + b"\0\xff\xd9"),
            ("少了结尾", whole[:-2], None),
            ("少了结尾，前面有一个 FF D9", noted[:-2], None),
            ("只有一半多", whole[: len(whole) * 3 // 4], None),
        ):
            with self.subTest(title):
                stored, suffix = upright(data, ".jpg", 95)
                self.assertEqual((stored[-2:], suffix), (b"\xff\xd9", ".jpg"))
                if expected is not None:
                    self.assertEqual(stored, expected)
                with Image.open(io.BytesIO(stored)) as picture:
                    picture.load()  # 缺了一截的话，Pillow 会在这里报错
                    self.assertEqual(picture.size, (60, 40))

    def test_the_list_only_has_images_the_page_can_open(self):
        key, names = self.add_images(2)
        for stray in ("手工放进来的 图.jpg", ".写到一半.jpg.tmp", "a.b.png", "Thumbs.db"):
            (self.root / "images" / key / stray).write_bytes(picture())
        self.assertEqual([image["name"] for image in self.images()], names)
        self.assertEqual(self.ok(self.client.get("/api/projects"))["projects"][0]["counts"]["total"], 2)

    def test_the_list_is_compressed_only_for_those_who_can_read_it(self):
        self.add_images(1)
        for accepted in ("gzip, br", "identity"):
            response = self.client.get(f"{self.url}/images", headers={"Accept-Encoding": accepted})
            self.assertEqual(response.headers.get("Content-Encoding"), "gzip" if "gzip" in accepted else None)
            self.assertEqual(len(self.ok(response)["images"]), 1)

    def test_paths_cannot_leave_the_project(self):
        for path in ("..%2F..%2Fsecret/a", "照片/..%2F..%2Fa", "a.b/c"):
            response = self.client.get(f"{self.url}/images/{path}/file")
            self.assertIn(response.status_code, (404, 422), path)


class DeleteTest(AppCase):
    def test_deleting_takes_the_label_along(self):
        key, names = self.add_images(3)
        self.ok(self.save(key, names[1], [box()]))
        body = {"images": [{"batch": key, "name": names[1]}, {"batch": key, "name": "早就不在了"}]}
        self.assertEqual(self.ok(self.client.post(f"{self.url}/images/delete", json=body)), {"deleted": 1})
        self.assertEqual([image["name"] for image in self.images()], [names[0], names[2]])
        self.assertFalse((self.root / "labels" / key / f"{names[1]}.txt").exists())
        self.assertFalse(self.ok(self.upload(key, "再来.png", picture(1)), 201)["duplicate"])  # 删了就能再传

    def test_deleting_a_batch(self):
        key, _ = self.add_images(2)
        self.ok(self.client.delete(f"{self.url}/batches/{key}"), 204)
        self.assertEqual(self.ok(self.client.get(f"{self.url}/batches"))["batches"], [])
        self.assertFalse((self.root / "images" / key).exists())

    def test_clearing_away_an_empty_batch(self):
        """上传的全是重复图片，页面会收走刚建的空批次。这时可能已经有人往里挪了图片，那就要留着。"""
        key, names = self.add_images(1)
        for batch in (key, self.batch("空的")):
            self.ok(self.client.delete(f"{self.url}/batches/{batch}", params={"only_if_empty": True}), 204)
        self.assertEqual([batch["key"] for batch in self.ok(self.client.get(f"{self.url}/batches"))["batches"]], [key])
        self.assertEqual([image["name"] for image in self.images()], names)


class VideoTest(AppCase):
    imports = dataclasses.replace(ImportSettings(), max_frames_per_video=20)

    def send(self, data: bytes, *, name: str = "厨房 01.mp4", interval: float = 1.0):
        return self.client.post(f"{self.url}/videos", params={"name": name, "interval_seconds": interval}, content=data)

    def frames(self) -> list[int]:
        return [int(image["name"][-6:]) for image in self.images()]

    def test_frames_are_taken_at_the_interval_and_can_get_denser(self):
        data = video(self.temp / "v.mp4")  # 5 秒，每秒 10 帧
        first = self.ok(self.send(data), 202)
        self.assertEqual(self.finish(first["job"]), "新增 5 帧")
        self.assertEqual(self.frames(), [0, 10, 20, 30, 40])
        name = self.images()[1]["name"]
        self.ok(self.save(first["batch"], name, [box()]))
        again = self.ok(self.send(data, name="改了名.mp4", interval=0.5), 202)
        self.assertEqual(again["batch"], first["batch"])  # 看内容，不看名字
        self.assertEqual(self.finish(again["job"]), "新增 5 帧")
        self.assertEqual(len(self.annotation(first["batch"], name)["boxes"]), 1)  # 原来的标注没动

    def test_deleted_frames_stay_deleted(self):
        data = video(self.temp / "v.mp4")
        first = self.ok(self.send(data), 202)
        self.finish(first["job"])
        gone = {"batch": first["batch"], "name": self.images()[2]["name"]}
        self.ok(self.client.post(f"{self.url}/images/delete", json={"images": [gone]}))
        self.finish(self.ok(self.send(data), 202)["job"])
        self.assertEqual(self.frames(), [0, 10, 30, 40])

    def test_a_video_that_would_give_too_many_frames_is_refused_first(self):
        detail = self.fails(self.send(video(self.temp / "v.mp4"), interval=0.1), 422, "TOO_MANY_FRAMES")
        self.assertIn("0.25 秒以上", detail)
        self.assertEqual(self.ok(self.client.get(f"{self.url}/batches"))["batches"], [])
        self.assertEqual(list((self.root / ".cache" / "uploads").iterdir()), [])  # 不留下收到的文件

    def test_not_a_video(self):
        self.fails(self.send(b"x" * 100), 422, "VIDEO_UNREADABLE")
        self.fails(self.send(b"x", name="a.txt"), 415, "UNSUPPORTED_FILE")


class FolderTest(AppCase):
    def folder(self, classes: str | None = "person\nhead\n"):
        root = self.temp / "旧数据集"
        for index, subset in enumerate(("train", "train", "val")):
            (root / "images" / subset).mkdir(parents=True, exist_ok=True)
            (root / "labels" / subset).mkdir(parents=True, exist_ok=True)
            (root / "images" / subset / f"{index}.png").write_bytes(picture(100 + index))
        (root / "labels" / "train" / "0.txt").write_text("1 0.5 0.5 0.2 0.2\n", "utf-8")
        (root / "labels" / "train" / "1.txt").write_text("", "utf-8")  # 负样本
        # 2.png 没有标注
        if classes is not None:
            (root / "classes.txt").write_text(classes, "utf-8")
        return root

    def bring(self, root, unknown: str = "add"):
        return self.client.post(f"{self.url}/folder", json={"path": str(root), "unknown_classes": unknown})

    def class_names(self) -> list[str]:
        return [item["name"] for item in self.ok(self.client.get(f"{self.url}/classes"))["classes"]]

    def test_images_and_labels_come_in_together(self):
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["Head"]}), 201)
        result = self.finish(self.ok(self.bring(self.folder()), 202))
        self.assertIn("导入 3 张图片，2 张带标注", result)
        images = self.images(classes=True)
        self.assertEqual([image["status"] for image in images], ["done", "done", "pending"])
        # 数据集里的 1 号 head 对上了项目里的 2 号 Head；没用到的 person 不加进来
        self.assertEqual([image["class_ids"] for image in images], [[2], [], []])
        self.assertEqual(self.class_names(), ["人", "人头", "Head"])

    def test_unknown_classes_are_added_or_dropped(self):
        self.finish(self.ok(self.bring(self.folder(), "drop"), 202))
        self.assertEqual(self.class_names(), ["人", "人头"])
        self.assertEqual(self.images(classes=True)[0]["class_ids"], [])
        for image in self.images():
            self.ok(self.client.post(f"{self.url}/images/delete", json={"images": [
                {"batch": image["batch"], "name": image["name"]}]}))
        self.assertIn("新加了类别：head", self.finish(self.ok(self.bring(self.folder()), 202)))
        self.assertEqual(self.class_names(), ["人", "人头", "head"])

    def test_names_from_a_yaml_and_polygons(self):
        root = self.folder(classes=None)
        (root / "data.yaml").write_text("names:\n  0: 人头\n  1: 人\n", "utf-8")
        (root / "labels" / "train" / "0.txt").write_text("1 0.2 0.2 0.6 0.2 0.6 0.8 0.2 0.8\n这行坏了\n", "utf-8")
        self.assertIn("1 个框没有要", self.finish(self.ok(self.bring(root), 202)))
        first = self.images()[0]
        boxes = self.annotation(first["batch"], first["name"])["boxes"]
        self.assertEqual([(item["class_id"], round(item["x1"], 3), round(item["y2"], 3)) for item in boxes], [(0, 0.2, 0.8)])

    def test_boxes_reaching_outside_are_cut(self):
        """人被画面边挡住一半，有的数据集也按整个人框：切到图片边上，不能丢。写成像素的才不要。"""
        root = self.folder("人\n人头\n")
        lines = (
            "0 0.95 0.5 0.3 0.8",  # 右边伸出去
            "1 0.1 0.3 0.4 1.4",  # 左边、上面、下面都伸出去，比图片还高
            "0 0.5 0.5 0.2 0.2",  # 在里面的一点不变
            "0 1.2 0.5 0.6 0.4",  # 中心在图片外面
            "0 320 240 100 80",  # 像素
        )
        (root / "labels" / "train" / "0.txt").write_text("\n".join(lines), "utf-8")
        self.assertIn("2 个框没有要", self.finish(self.ok(self.bring(root), 202)))
        first = self.images()[0]
        boxes = self.annotation(first["batch"], first["name"])["boxes"]
        self.assertEqual(
            [(item["class_id"], *(round(item[side], 6) for side in ("x1", "y1", "x2", "y2"))) for item in boxes],
            [(0, 0.8, 0.1, 1.0, 0.9), (1, 0.0, 0.0, 0.3, 1.0), (0, 0.4, 0.4, 0.6, 0.6)],
        )

    def test_importing_again_changes_nothing_a_person_did(self):
        root = self.folder("人\n人头\n")
        self.finish(self.ok(self.bring(root), 202))
        first = self.images()[0]
        self.ok(self.save(first["batch"], first["name"], [box(0), box(0)]))
        self.assertIn("3 张项目里已经有了", self.finish(self.ok(self.bring(root), 202)))
        self.assertEqual(len(self.annotation(first["batch"], first["name"])["boxes"]), 2)
        self.assertEqual(len(self.ok(self.client.get(f"{self.url}/batches"))["batches"]), 1)  # 没有留下空批次

    def link(self, place, target) -> None:
        try:
            place.symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("这台机器不让建链接（Windows 要开开发者模式）")

    def test_links_are_followed_once(self):
        root = self.folder()
        other = self.temp / "另一块硬盘"
        other.mkdir()
        (other / "远处.png").write_bytes(picture(200))
        self.link(root / "images" / "更多", other)
        self.link(other / "绕回来", root)
        self.link(root / "images" / "断了.png", self.temp / "没有这个")
        result = self.finish(self.ok(self.bring(root), 202))
        self.assertIn("导入 4 张图片", result)
        self.assertIn("1 张读不出来", result)

    def test_folders_that_cannot_be_used(self):
        self.fails(self.bring(self.temp / "没有"), 404, "FOLDER_NOT_FOUND")
        self.fails(self.bring(self.root), 404, "FOLDER_NOT_FOUND")  # 项目自己
        (self.temp / "空的").mkdir()
        self.assertIn("没有图片", self.wait(self.ok(self.bring(self.temp / "空的"), 202))["error"])


if __name__ == "__main__":
    unittest.main()
