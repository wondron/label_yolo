"""服务本身：别的网站进不来、出错的样子、后台任务、配置。"""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from app.core.constants import BACKEND_DIR, CONFIG_FILE, PASSWORD_VARIABLE
from app.core.enums import JobKind, JobStatus
from app.core.errors import AppError
from app.core.session import SessionKeeper
from app.core.settings import ServerSettings, load_settings
from app.repositories.naming import natural_key, slugify
from app.repositories.places import Places
from app.workers.jobs import Job, JobManager
from tests.support import AppCase, picture


class LocalOnlyTest(AppCase):
    """没设密码、只在本机用。"""

    def test_other_websites_are_kept_out(self):
        """用户打开的任何网页都能让浏览器往本机发请求。"""
        self.fails(self.client.delete(self.url, headers={"Origin": "https://evil.example"}), 403, "FORBIDDEN")
        self.fails(self.client.get("/api/projects", headers={"Origin": "null"}), 403, "FORBIDDEN")
        self.fails(self.client.get("/api/projects", headers={"Origin": "http://localhost:3000"}), 403, "FORBIDDEN")
        # 有的网站会把自己的域名解析到 127.0.0.1，那样 Origin 和 Host 是一样的
        rebound = {"Host": "evil.example", "Origin": "http://evil.example"}
        self.fails(self.client.get("/api/projects", headers=rebound), 403, "FORBIDDEN")
        same = {"Host": "localhost:5185", "Origin": "http://localhost:5185"}
        self.ok(self.client.get("/api/projects", headers=same))
        self.ok(self.client.get("/api/projects", headers={"Host": "127.0.0.1:8350"}))

    def test_no_login_needed(self):
        self.assertEqual(self.ok(self.client.get("/api/session")), {"required": False, "logged_in": True})

    def test_every_failure_looks_the_same(self):
        self.fails(self.client.get("/api/没有这个接口"), 404, "NOT_FOUND")
        self.fails(self.client.post("/api/projects", json={}), 422, "VALIDATION_ERROR")
        self.fails(self.client.get("/api/projects/00000000"), 404, "PROJECT_NOT_FOUND")
        response = self.client.get("/api/health", headers={"X-Trace-Id": "abc-1"})
        self.assertEqual(response.headers["X-Trace-Id"], "abc-1")


class ServerTest(AppCase):
    """放在服务器上：别的电脑用服务器的地址打开，要登录，只能用开放的文件夹。"""

    server = ServerSettings(host="0.0.0.0", password="很长的密码1")
    roots = ("数据", "开放")

    def start(self):
        client = super().start()
        client.base_url = "http://192.168.1.20:8350"
        if not getattr(self, "stay_out", False):
            self.ok(client.post("/api/login", json={"password": "很长的密码1"}))
        return client

    def test_nothing_without_the_password(self):
        self.stay_out = True
        client = self.start()
        self.assertEqual(client.get("/api/session").json(), {"required": True, "logged_in": False})
        for request in (client.get("/api/projects"), client.delete(self.url), client.get("/api/folders"),
                        client.get(f"{self.url}/images/a/b/file")):
            self.fails(request, 401, "LOGIN_REQUIRED")
        self.fails(client.post("/api/login", json={"password": "猜的"}), 401, "PASSWORD_WRONG")
        self.fails(client.get("/api/projects"), 401, "LOGIN_REQUIRED")
        self.ok(client.get("/api/health"))

    def test_the_cookie(self):
        cookie = self.client.post("/api/login", json={"password": "很长的密码1"}).headers["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=strict", cookie)
        self.ok(self.start().get("/api/projects", headers={"Cookie": cookie.split(";")[0]}))  # 后端重启以后还能用
        self.ok(self.client.post("/api/logout"), 204)
        self.fails(self.client.get("/api/projects"), 401, "LOGIN_REQUIRED")

    def test_forged_and_expired_cookies(self):
        keeper = SessionKeeper("很长的密码1")
        good = keeper.issue()
        self.assertTrue(keeper.valid(good))
        expires, signature = good.split(".")
        for token in (None, "", ".", good + "0", f"{int(expires) + 1}.{signature}", SessionKeeper("别的密码").issue()):
            self.assertFalse(keeper.valid(token), token)
        with mock.patch("app.core.session.time.time", return_value=int(expires) + 1):
            self.assertFalse(keeper.valid(good))

    def test_other_websites_are_kept_out_here_too(self):
        self.fails(self.client.delete(self.url, headers={"Origin": "https://evil.example"}), 403, "FORBIDDEN")
        self.ok(self.client.get("/api/projects", headers={"Origin": "http://192.168.1.20:8350"}))

    def test_only_the_opened_folders_can_be_used(self):
        inside, outside = self.temp / "开放" / "图", self.temp / "私人"
        for folder in (inside, outside):
            folder.mkdir(parents=True)
            (folder / "a.png").write_bytes(picture(len(folder.name)))
        top = self.ok(self.client.get("/api/folders"))
        self.assertEqual((top["path"], [item["name"] for item in top["folders"]]),
                         (None, [str(self.temp / "数据"), str(self.temp / "开放")]))
        opened = self.ok(self.client.get("/api/folders", params={"path": top["folders"][1]["path"]}))
        self.assertEqual(([item["name"] for item in opened["folders"]], opened["parent"], opened["images"]), (["图"], "", 0))
        deeper = self.ok(self.client.get("/api/folders", params={"path": opened["folders"][0]["path"]}))
        self.assertEqual((deeper["images"], deeper["parent"]), (1, str(self.temp / "开放")))
        for place in (outside, inside / ".." / ".." / "私人", self.temp):
            self.fails(self.client.get("/api/folders", params={"path": str(place)}), 403, "PATH_NOT_ALLOWED")
            self.fails(self.client.post(f"{self.url}/folder", json={"path": str(place)}), 403, "PATH_NOT_ALLOWED")
            self.fails(self.client.post("/api/projects", json={"name": "x", "path": str(place / "x")}), 403, "PATH_NOT_ALLOWED")
            self.fails(self.client.post("/api/projects/open", json={"path": str(place)}), 403, "PATH_NOT_ALLOWED")
        self.assertIn("导入 1 张", self.finish(self.ok(self.client.post(f"{self.url}/folder", json={"path": str(inside)}), 202)))

    def test_links_do_not_lead_outside(self):
        inside, outside = self.temp / "开放" / "图", self.temp / "私人"
        for folder in (inside, outside):
            folder.mkdir(parents=True)
        (outside / "a.png").write_bytes(picture())
        try:
            (inside / "链接").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("这台机器不让建链接（Windows 要开开发者模式）")
        self.fails(self.client.get("/api/folders", params={"path": str(inside / "链接")}), 403, "PATH_NOT_ALLOWED")
        job = self.wait(self.ok(self.client.post(f"{self.url}/folder", json={"path": str(inside)}), 202))
        self.assertIn("没有图片", job["error"])
        self.assertIn("没有开放的位置", job["error"])

    def test_a_single_opened_folder_is_the_top_itself(self):
        (self.temp / "数据集" / "街道").mkdir(parents=True)
        places = Places((self.temp / "数据集",))
        top = places.browse(None)
        self.assertEqual((top.path, top.parent), (str(self.temp / "数据集"), None))
        self.assertEqual(places.browse(top.folders[0][1]).parent, top.path)

    def test_a_folder_that_is_not_there(self):
        self.fails(self.client.get("/api/folders", params={"path": str(self.temp / "开放" / "没有")}), 404, "FOLDER_NOT_FOUND")


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.jobs = JobManager()
        self.jobs.start()
        self.addCleanup(self.jobs.stop)
        self.gate = threading.Event()
        self.addCleanup(self.gate.set)
        self.cleaned: list[str] = []

    def job(self, work=None, *, batch: str = "a", kind: JobKind = JobKind.EXTRACT) -> Job:
        def wait_at_the_gate(job: Job) -> str:
            while not self.gate.wait(0.01):
                job.check()
            return "好了"

        return Job(kind=kind, project_id="p", title="抽帧", subject=batch, work=work or wait_at_the_gate,
                   batches=frozenset({batch}), clean_up=lambda: self.cleaned.append(batch))

    def ended(self, job: Job) -> JobStatus:
        for _ in range(500):
            if not job.active:
                return job.status
            threading.Event().wait(0.01)
        self.fail("任务没有结束")

    def test_a_busy_batch_cannot_be_deleted_or_used_twice(self):
        running = self.jobs.submit(self.job())
        with self.assertRaises(AppError) as caught:
            self.jobs.submit(self.job())
        self.assertEqual(caught.exception.code, "BATCH_BUSY")
        with self.assertRaises(AppError):
            self.jobs.hold("p", ["a"]).__enter__()
        self.gate.set()
        self.assertEqual(self.ended(running), JobStatus.FINISHED)
        with self.jobs.hold("p", ["a"]), self.assertRaises(AppError):
            self.jobs.submit(self.job())

    def test_stopping_a_running_and_a_waiting_job(self):
        running, waiting = self.jobs.submit(self.job()), self.jobs.submit(self.job(batch="b"))
        self.jobs.cancel("p", waiting.id)
        self.jobs.cancel("p", running.id)
        self.assertEqual((self.ended(waiting), self.ended(running)), (JobStatus.CANCELLED, JobStatus.CANCELLED))
        self.assertEqual(sorted(self.cleaned), ["a", "b"])  # 收到的文件都删了

    def test_one_failure_does_not_stop_the_next(self):
        def explode(job: Job) -> str:
            raise RuntimeError("内部细节")

        broken = self.jobs.submit(self.job(explode))
        self.gate.set()
        after = self.jobs.submit(self.job(batch="b"))
        self.assertEqual((self.ended(broken), self.ended(after)), (JobStatus.FAILED, JobStatus.FINISHED))
        self.assertNotIn("内部细节", broken.error or "")

    def test_labelling_does_not_wait_for_imports(self):
        self.jobs.submit(self.job())
        other = self.jobs.submit(self.job(lambda job: "标完了", batch="b", kind=JobKind.AUTO_LABEL))
        self.assertEqual(self.ended(other), JobStatus.FINISHED)

    def test_a_long_queue_loses_nothing(self):
        jobs = [self.jobs.submit(self.job(batch=str(number))) for number in range(150)]
        self.assertEqual(len(self.jobs.list("p")), 150)
        for job in jobs:
            self.jobs.cancel("p", job.id)


class SettingsTest(unittest.TestCase):
    def load(self, text: str, local: str | None = None):
        with tempfile.TemporaryDirectory() as directory:
            path, local_path = Path(directory) / "config.yaml", Path(directory) / "config.local.yaml"
            path.write_text(text, encoding="utf-8")
            if local is not None:
                local_path.write_text(local, encoding="utf-8")
            return load_settings(path, local_path)

    def test_the_shipped_config_is_for_this_machine_only(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = load_settings(CONFIG_FILE, Path(directory) / "没有")
        self.assertEqual((settings.server.port, settings.server.local_only, settings.server.password), (8350, True, None))
        self.assertIsNone(settings.storage.allowed_roots)

    def test_mistakes_are_named(self):
        for text, part in (
            ("SERVER_CONFIG: {port: abc}", "SERVER_CONFIG.port"),
            ("MODEL_CONFIG: {confidence: 25}", "MODEL_CONFIG.confidence"),
            ("IMPORT_CONFIG: {max_image: 5}", "max_image"),
            ("SERVER: {port: 1}", "SERVER"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, part):
                self.load(text)

    def test_the_local_file_wins_one_item_at_a_time(self):
        settings = self.load("SERVER_CONFIG: {port: 9000}\nMODEL_CONFIG: {confidence: 0.4}",
                             "SERVER_CONFIG: {host: 0.0.0.0, password: '123456'}")
        self.assertEqual((settings.server.host, settings.server.port, settings.server.password), ("0.0.0.0", 9000, "123456"))
        self.assertEqual(settings.model.confidence, 0.4)

    def test_open_to_others_needs_a_password(self):
        with self.assertRaisesRegex(ValueError, "访问密码"):
            self.load("SERVER_CONFIG: {host: 0.0.0.0}")
        with self.assertRaisesRegex(ValueError, "太短"):
            self.load("SERVER_CONFIG: {host: 0.0.0.0, password: '123'}")
        with self.assertRaisesRegex(ValueError, "引号"):
            self.load("SERVER_CONFIG: {host: 0.0.0.0, password: 012345}")
        self.assertIsNone(self.load("SERVER_CONFIG: {host: 0.0.0.0, require_password: false}").server.password)

    def test_the_password_can_come_from_the_environment(self):
        with mock.patch.dict("os.environ", {PASSWORD_VARIABLE: "从环境变量来"}):
            self.assertEqual(self.load("SERVER_CONFIG: {host: 0.0.0.0, password: '写在配置文件里'}").server.password, "从环境变量来")
        with mock.patch.dict("os.environ", {PASSWORD_VARIABLE: ""}):  # 设了但是空的，等于没设
            self.assertEqual(self.load("SERVER_CONFIG: {password: '写在配置文件里'}").server.password, "写在配置文件里")

    def test_the_docker_config(self):
        """和 docker-compose.yml 里挂进去的位置对得上。"""
        with mock.patch.dict("os.environ", {PASSWORD_VARIABLE: "从环境变量来"}):
            settings = load_settings(CONFIG_FILE, BACKEND_DIR.parent / "deploy" / "config.docker.yaml")
        self.assertFalse(settings.server.local_only)
        self.assertEqual([root.name for root in settings.storage.allowed_roots], ["datasets", "data"])

    def test_open_to_others_shows_only_the_data(self):
        """没写开放哪些文件夹时，不能让连上来的人把整台服务器看个遍。"""
        settings = self.load("SERVER_CONFIG: {host: 0.0.0.0, password: '123456'}\nSTORAGE_CONFIG: {data_dir: x}")
        self.assertEqual(settings.storage.allowed_roots, (settings.storage.data_dir,))
        settings = self.load("SERVER_CONFIG: {password: '123456'}\nSTORAGE_CONFIG: {data_dir: x}")  # 只监听本机，前面放了 nginx
        self.assertEqual(settings.storage.allowed_roots, (settings.storage.data_dir,))
        settings = self.load("STORAGE_CONFIG: {allowed_roots: [y]}")
        self.assertEqual([root.name for root in settings.storage.allowed_roots], ["y", "data"])


class NamingTest(unittest.TestCase):
    def test_names_are_safe_as_paths(self):
        self.assertEqual(slugify("厨房 01/../x"), "厨房_01_x")
        self.assertEqual(slugify("..."), "item")
        self.assertEqual(slugify("con"), "con_")

    def test_numbers_sort_by_size(self):
        self.assertEqual(sorted(["b", "a10", "a2"], key=natural_key), ["a2", "a10", "b"])


if __name__ == "__main__":
    unittest.main()
