"""后台任务：抽帧、从文件夹导入、自动标注、训练分类器、标注质检、导出。

三条队伍各跑各的（导入、模型、导出），同一条里一个接一个，所以标注到一半也能导入新图片，而显卡一次只跑一个模型。
任务只在内存里：后端重启就没了，但已经做完的部分都在，重新开始一次会接着做。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from app.core.enums import JobKind, JobStatus
from app.core.errors import INTERNAL_DETAIL, AppError, storage_error
from app.repositories.projects import utc_now

logger = logging.getLogger("jobs")

_LANES = {
    JobKind.EXTRACT: "import", JobKind.FOLDER: "import", JobKind.AUTO_LABEL: "model", JobKind.TRAIN: "model",
    JobKind.LABEL_CHECK: "model", JobKind.EXPORT: "export",
}
_KEEP = 100  # 做完的记住最近多少个
_STOP_TIMEOUT_SECONDS = 20.0  # 够它做完手上这一份；加载模型停不下来


class JobStopped(Exception):
    """用户按了停止，或者后端要退出。"""


@dataclass(slots=True, eq=False)
class Job:
    kind: JobKind
    project_id: str
    title: str  # 在做什么：抽帧、自动标注……
    subject: str  # 对谁做：视频名、模型名……
    target: str | None = field(default=None, kw_only=True)  # 训练的是哪个分类器：页面靠它找到自己的任务
    work: Callable[[Job], str] | None = field(repr=False)  # 干活；返回完成后给人看的一句话。做完就放掉
    batches: frozenset[str] = frozenset()  # 要用到哪几批图片：做的时候不许删它们，也不许挪进挪出
    clean_up: Callable[[], None] | None = field(default=None, repr=False)  # 不管成没成，最后都要做的
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    created_at: str = field(default_factory=utc_now)
    status: JobStatus = JobStatus.QUEUED
    done: int = 0
    total: int = 0  # 0：还不知道一共多少
    note: str | None = None  # 进行中的说明，比如正在加载模型
    result: str | None = None
    error: str | None = None
    stop_asked: bool = False

    @property
    def active(self) -> bool:
        return self.status in (JobStatus.QUEUED, JobStatus.RUNNING)

    def check(self) -> None:
        """每做完一份调一次，该停的时候从这里跳出去。"""
        if self.stop_asked:
            raise JobStopped


class JobManager:
    def __init__(self) -> None:
        self._changed = threading.Condition()  # 保护下面几样
        self._jobs: list[Job] = []
        self._queues: dict[str, deque[Job]] = {lane: deque() for lane in dict.fromkeys(_LANES.values())}
        self._held: set[tuple[str, str]] = set()
        self._stopping = False
        self._threads = [
            threading.Thread(target=self._run_lane, args=(lane,), name=f"job-{lane}", daemon=True)
            for lane in self._queues
        ]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        with self._changed:
            self._stopping = True
            waiting = [job for queue in self._queues.values() for job in queue]
            for queue in self._queues.values():
                queue.clear()
            for job in self._jobs:
                job.stop_asked = True
            self._changed.notify_all()
        for job in waiting:
            self._finish(job, JobStatus.CANCELLED)
        for thread in self._threads:
            if thread.is_alive():
                thread.join(_STOP_TIMEOUT_SECONDS)

    # -- 交任务、看任务 ------------------------------------------------------------------------

    def submit(self, job: Job, *, register: Callable[[], None] | None = None) -> Job:
        """register：确定收下以后、开始做之前要写的记录。"""
        with self._changed:
            self._refuse_busy(job.project_id, job.batches)
            if register is not None:
                register()
            finished = [old for old in self._jobs if not old.active]
            for old in finished[:-_KEEP]:
                self._jobs.remove(old)
            self._jobs.append(job)
            self._queues[_LANES[job.kind]].append(job)
            self._changed.notify_all()
        return job

    def list(self, project_id: str) -> list[Job]:
        """最近的在前。"""
        with self._changed:
            return [job for job in reversed(self._jobs) if job.project_id == project_id]

    def cancel(self, project_id: str, job_id: str) -> Job:
        with self._changed:
            job = next((job for job in self._jobs if job.project_id == project_id and job.id == job_id), None)
            if job is None:
                raise AppError("JOB_NOT_FOUND", "没有这个任务，后端可能重启过")
            job.stop_asked = True
            queue = self._queues[_LANES[job.kind]]
            waiting = job in queue
            if waiting:
                queue.remove(job)
        if waiting:
            self._finish(job, JobStatus.CANCELLED)
        return job

    @contextmanager
    def hold(self, project_id: str, batches: Iterable[str]) -> Iterator[None]:
        """拿着这几批图片期间，不会有任务在用它们，也不会有新的开始用。删除、挪动前要先拿着。"""
        keys = frozenset(batches)
        with self._changed:
            self._refuse_busy(project_id, keys)
            self._held |= {(project_id, key) for key in keys}
        try:
            yield
        finally:
            with self._changed:
                self._held -= {(project_id, key) for key in keys}

    def _refuse_busy(self, project_id: str, batches: frozenset[str]) -> None:
        for job in self._jobs:
            if job.active and job.project_id == project_id and job.batches & batches:
                raise AppError("BATCH_BUSY", f"这批图片正在{job.title}，请等它做完，或者先停止")
        if any((project_id, key) in self._held for key in batches):
            raise AppError("BATCH_BUSY", "这批图片正在被删除或者挪动，请稍后再试")

    # -- 干活的线程 ----------------------------------------------------------------------------

    def _run_lane(self, lane: str) -> None:
        queue = self._queues[lane]
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._stopping or queue)
                if self._stopping:
                    return
                job = queue.popleft()
                job.status = JobStatus.RUNNING
            started = time.monotonic()
            logger.info("开始%s（任务 %s，项目 %s）", job.title, job.id, job.project_id)
            status, message = self._process(job)
            if status is JobStatus.FINISHED:
                job.result = message
            else:
                job.error = message
            self._finish(job, status)
            logger.info("%s%s，用时 %.1f 秒，处理了 %d 份（任务 %s）", job.title,
                        {JobStatus.FINISHED: "完成", JobStatus.CANCELLED: "停止了"}.get(status, "失败"),
                        time.monotonic() - started, job.done, job.id)

    @staticmethod
    def _process(job: Job) -> tuple[JobStatus, str | None]:
        try:
            return JobStatus.FINISHED, job.work(job)
        except JobStopped:
            return JobStatus.CANCELLED, None
        except AppError as exc:
            logger.warning("%s失败：%s", job.title, exc.detail)
            return JobStatus.FAILED, exc.detail
        except OSError as exc:
            logger.exception("%s失败", job.title)
            return JobStatus.FAILED, storage_error(exc).detail
        except Exception:  # 不管出了什么事，这个线程都要活着做下一个
            logger.exception("%s失败", job.title)
            return JobStatus.FAILED, INTERNAL_DETAIL

    @staticmethod
    def _finish(job: Job, status: JobStatus) -> None:
        if job.clean_up is not None:
            try:
                job.clean_up()
            except OSError as exc:  # 留着也只占地方，下次启动会清
                logger.warning("任务 %s 的收尾没做成：%s", job.id, exc)
        job.work = job.clean_up = None  # 做完的任务只留着给人看：干活时用到的东西可能很大，不能跟着一直占着内存
        job.note = None
        job.status = status  # 最后改：看到「结束」的人也一定能看到结果
