"""服务本身：别的网站进不来、出错的样子、后台任务、配置。"""

import tempfile
import threading
import unittest
from pathlib import Path

from app.core.constants import CONFIG_FILE
from app.core.enums import JobKind, JobStatus
from app.core.errors import AppError
from app.core.settings import load_settings
from app.repositories.naming import natural_key, slugify
from app.workers.jobs import Job, JobManager
from tests.support import AppCase


class LocalOnlyTest(AppCase):
    def test_other_websites_are_kept_out(self):
        """没有登录，用户打开的任何网页都能让浏览器往本机发请求。"""
        evil = {"Origin": "https://evil.example"}
        self.fails(self.client.delete(self.url, headers=evil), 403, "FORBIDDEN")
        self.fails(self.client.get("/api/projects", headers={"Host": "evil.example"}), 403, "FORBIDDEN")
        self.fails(self.client.get("/api/projects", headers={"Origin": "null"}), 403, "FORBIDDEN")
        self.ok(self.client.get("/api/projects", headers={"Origin": "http://localhost:5185"}))
        self.ok(self.client.get("/api/projects", headers={"Host": "127.0.0.1:8350"}))

    def test_every_failure_looks_the_same(self):
        self.fails(self.client.get("/api/没有这个接口"), 404, "NOT_FOUND")
        self.fails(self.client.post("/api/projects", json={}), 422, "VALIDATION_ERROR")
        self.fails(self.client.get("/api/projects/00000000"), 404, "PROJECT_NOT_FOUND")
        response = self.client.get("/api/health", headers={"X-Trace-Id": "abc-1"})
        self.assertEqual(response.headers["X-Trace-Id"], "abc-1")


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
    def load(self, text: str):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text(text, encoding="utf-8")
            return load_settings(path)

    def test_the_shipped_config_is_valid(self):
        self.assertEqual(load_settings(CONFIG_FILE).server.port, 8350)

    def test_mistakes_are_named(self):
        for text, part in (
            ("SERVER_CONFIG: {port: abc}", "SERVER_CONFIG.port"),
            ("MODEL_CONFIG: {confidence: 25}", "MODEL_CONFIG.confidence"),
            ("IMPORT_CONFIG: {max_image: 5}", "max_image"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, part):
                self.load(text)


class NamingTest(unittest.TestCase):
    def test_names_are_safe_as_paths(self):
        self.assertEqual(slugify("厨房 01/../x"), "厨房_01_x")
        self.assertEqual(slugify("..."), "item")
        self.assertEqual(slugify("con"), "con_")

    def test_numbers_sort_by_size(self):
        self.assertEqual(sorted(["b", "a10", "a2"], key=natural_key), ["a2", "a10", "b"])


if __name__ == "__main__":
    unittest.main()
