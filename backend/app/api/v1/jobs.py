from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ProjectDep, StateDep
from app.schemas.common import errors
from app.schemas.jobs import JobItem, JobListResponse, job_item

router = APIRouter(prefix="/projects/{project_id}/jobs", tags=["jobs"])


@router.get("", response_model=JobListResponse, summary="后台任务，最近的在前", description="有任务在做时反复调用就能看到进度。")
def list_jobs(state: StateDep, project: ProjectDep) -> JobListResponse:
    return JobListResponse(jobs=[job_item(job) for job in state.jobs.list(project.id)])


@router.delete(
    "/{job_id}", response_model=JobItem, summary="停止任务", description="做完手上这一份就停，已经做好的都留着。",
    responses=errors(404),
)
def stop_job(state: StateDep, project: ProjectDep, job_id: str) -> JobItem:
    return job_item(state.jobs.cancel(project.id, job_id))
