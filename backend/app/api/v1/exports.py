from __future__ import annotations

from dataclasses import asdict
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.api.deps import ImageName, ProjectDep, StateDep
from app.schemas.common import errors
from app.schemas.exports import ExportItem, ExportListResponse, StartExportRequest
from app.schemas.jobs import JobItem, job_item
from app.services.export_dataset import zip_folder

router = APIRouter(prefix="/projects/{project_id}/exports", tags=["exports"])


@router.get("", response_model=ExportListResponse, summary="导出过的数据集", responses=errors(404))
def list_exports(state: StateDep, project: ProjectDep) -> ExportListResponse:
    return ExportListResponse(exports=[
        ExportItem(**asdict(summary), path=str(project.exports_dir / summary.name))
        for summary in state.export_dataset.list(project)
    ])


@router.post(
    "", response_model=JobItem, status_code=202, summary="导出成 YOLO 数据集",
    description="在后台做。只导出标好的图片；没标的、跳过的和待确认的不导出。", responses=errors(404, 409),
)
def start_export(state: StateDep, project: ProjectDep, body: StartExportRequest) -> JobItem:
    return job_item(state.export_dataset.start(
        project, keys=body.batches, mode=body.split, val_ratio=body.val_ratio, merge=body.merge_classes
    ))


@router.get("/{name}/download", summary="打成 zip 下载", responses=errors(404))
def download_export(state: StateDep, project: ProjectDep, name: ImageName) -> StreamingResponse:
    folder = state.export_dataset.folder(project, name)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.zip"}
    return StreamingResponse(zip_folder(folder), media_type="application/zip", headers=headers)


@router.delete(
    "/{name}", status_code=204, summary="删除这次导出", description="项目里的图片和标注不受影响。", responses=errors(404)
)
def delete_export(state: StateDep, project: ProjectDep, name: ImageName) -> None:
    state.export_dataset.delete(project, name)
