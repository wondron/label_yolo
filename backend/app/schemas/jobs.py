from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.enums import JobKind, JobStatus
from app.workers.jobs import Job


class JobItem(BaseModel):
    id: str
    kind: JobKind
    title: str = Field(description="在做什么：抽帧、自动标注……")
    subject: str = Field(description="对谁做：视频名、模型名……")
    target: str | None = Field(description="训练分类器时是分类器的名字，别的任务是 null")
    batches: list[str]
    status: JobStatus
    done: int
    total: int = Field(description="0 是还不知道一共多少")
    note: str | None
    result: str | None
    error: str | None
    created_at: str


class JobListResponse(BaseModel):
    jobs: list[JobItem]


def job_item(job: Job) -> JobItem:
    status = job.status  # 先读：读的过程中做完的，下一次再看到做完
    return JobItem(
        id=job.id, kind=job.kind, title=job.title, subject=job.subject, target=job.target, batches=sorted(job.batches),
        status=status, done=job.done, total=job.total, note=job.note, result=job.result, error=job.error,
        created_at=job.created_at,
    )
