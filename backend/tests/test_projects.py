"""项目和类别：一个项目一个文件夹，互不影响，文件拷走、拷回来都认得。"""

import json
import shutil
import unittest

from tests.support import AppCase, box


class ProjectTest(AppCase):
    def projects(self) -> list[dict]:
        return self.ok(self.client.get("/api/projects"))["projects"]

    def test_projects_do_not_share_anything(self):
        key, names = self.add_images(2)
        self.ok(self.save(key, names[0], [box()]))
        other = self.create("食材", ["番茄"])
        self.assertEqual(self.ok(self.client.get(f"/api/projects/{other['id']}/images"))["images"], [])
        counts = {project["name"]: project["counts"]["total"] for project in self.projects()}
        self.assertEqual(counts, {"行人 检测": 2, "食材": 0})
        self.assertEqual([project["classes"] for project in self.projects()], [["人", "人头"], ["番茄"]])

    def test_a_project_is_plain_files(self):
        self.assertEqual(self.root.name, "行人_检测")
        self.assertEqual((self.root / "classes.txt").read_text("utf-8"), "人\n人头\n")
        self.assertEqual(json.loads((self.root / "project.json").read_text("utf-8"))["name"], "行人 检测")

    def test_same_name_gets_its_own_folder(self):
        self.assertNotEqual(self.create("行人 检测")["path"], self.project["path"])

    def test_a_project_can_live_anywhere(self):
        place = self.temp / "别的地方" / "街景"
        project = self.create("街景", path=f'"{place}"')  # 「复制文件地址」带着引号
        self.assertEqual(project["path"], str(place))
        restarted = self.start()
        self.assertIn("街景", [item["name"] for item in restarted.get("/api/projects").json()["projects"]])

    def test_never_builds_a_project_over_existing_files(self):
        place = self.temp / "有东西"
        place.mkdir()
        (place / "重要.txt").write_text("别动", encoding="utf-8")
        body = {"name": "x", "path": str(place)}
        self.fails(self.client.post("/api/projects", json=body), 422, "PROJECT_PATH_INVALID")
        self.fails(self.client.post("/api/projects", json={"name": "x", "path": "相对路径"}), 422, "PROJECT_PATH_INVALID")
        self.assertEqual([path.name for path in place.iterdir()], ["重要.txt"])

    def test_removing_keeps_the_files_and_it_can_come_back(self):
        key, names = self.add_images(1)
        self.ok(self.client.delete(self.url), 204)
        self.assertEqual(self.projects(), [])
        self.assertEqual(self.start().get("/api/projects").json()["projects"], [])  # 重启也不会自己回来
        self.assertTrue((self.root / "project.json").is_file())
        back = self.ok(self.client.post("/api/projects/open", json={"path": str(self.root)}))
        self.assertEqual((back["id"], back["counts"]["total"]), (self.project["id"], 1))

    def test_a_copied_folder_is_found_and_gets_its_own_id(self):
        shutil.copytree(self.root, self.root.parent / "拷贝")
        found = self.projects()
        self.assertEqual(len(found), 2)
        self.assertEqual(len({project["id"] for project in found}), 2)

    def test_a_missing_project_does_not_hide_the_others(self):
        place = self.temp / "移动硬盘"
        gone = self.create("在移动硬盘上", path=str(place))
        shutil.rmtree(place)
        listed = self.ok(self.client.get("/api/projects"))
        self.assertEqual([project["name"] for project in listed["projects"]], ["行人 检测"])
        self.assertEqual([item["path"] for item in listed["missing"]], [str(place)])
        self.fails(self.client.get(f"/api/projects/{gone['id']}"), 404, "PROJECT_NOT_FOUND")

    def test_opening_a_folder_that_is_not_a_project(self):
        detail = self.fails(self.client.post("/api/projects/open", json={"path": str(self.temp)}), 422, "PROJECT_INVALID")
        self.assertIn("从文件夹导入", detail)


class ClassesTest(AppCase):
    def names(self) -> list[str]:
        return [item["name"] for item in self.ok(self.client.get(f"{self.url}/classes"))["classes"]]

    def test_ids_never_move(self):
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["烤盘", "推车"]}), 201)
        self.ok(self.client.patch(f"{self.url}/classes/1", json={"name": "头"}))
        self.assertEqual(self.names(), ["人", "头", "烤盘", "推车"])
        self.fails(self.client.delete(f"{self.url}/classes/1"), 409, "CLASS_IN_USE")  # 只能删最后一个
        self.ok(self.client.delete(f"{self.url}/classes/3"))
        self.assertEqual(self.names(), ["人", "头", "烤盘"])

    def test_a_class_in_use_stays(self):
        key, names = self.add_images(2)
        self.ok(self.save(key, names[0], [box(1), box(1)]))
        self.assertIn("2 个框", self.fails(self.client.delete(f"{self.url}/classes/1"), 409, "CLASS_IN_USE"))
        usage = self.ok(self.client.get(f"{self.url}/classes/usage"))["classes"]
        self.assertEqual([(item["done_boxes"], item["other_boxes"]) for item in usage], [(0, 0), (2, 0)])
        self.ok(self.save(key, names[0], []))
        self.ok(self.client.delete(f"{self.url}/classes/1"))

    def test_names_that_would_break_the_file_are_refused(self):
        self.fails(self.client.post(f"{self.url}/classes", json={"names": ["人"]}), 409, "CLASS_NAME_EXISTS")
        self.fails(self.client.post(f"{self.url}/classes", json={"names": ["  "]}), 422, "VALIDATION_ERROR")
        self.ok(self.client.post(f"{self.url}/classes", json={"names": ["小\n孩"]}), 201)  # 换行变成空格
        self.assertEqual(self.names(), ["人", "人头", "小 孩"])

    def test_two_same_names_leave_no_half_made_project(self):
        self.fails(self.client.post("/api/projects", json={"name": "新", "classes": ["a", "A"]}), 409, "CLASS_NAME_EXISTS")
        self.assertEqual(len(self.ok(self.client.get("/api/projects"))["projects"]), 1)

    def test_a_blank_line_is_reported_not_guessed(self):
        (self.root / "classes.txt").write_text("人\n\n人头\n", encoding="utf-8")
        self.assertIn("第 2 行", self.fails(self.client.get(f"{self.url}/classes"), 409, "CLASSES_FILE_INVALID"))


if __name__ == "__main__":
    unittest.main()
