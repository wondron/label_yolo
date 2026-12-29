from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.api.deps import ProjectDep, StateDep
from app.schemas.classifiers import (
    BatchBoxesItem,
    BoxCountItem,
    BoxCountsResponse,
    BoxPairItem,
    CheckResultItem,
    ClassifierItem,
    ClassifierListResponse,
    CreateClassifierRequest,
    MinSide,
    TrainingItem,
    TrainRequest,
    UpdateClassifierRequest,
)
from app.schemas.common import errors
from app.schemas.jobs import JobItem, job_item
from app.services.box_classifiers import MIN_BOXES, CheckResult, ClassifierView, training_problem

router = APIRouter(prefix="/projects/{project_id}/classifiers", tags=["classifiers"])

ClassifierName = Annotated[str, Path(description="分类器的名字，比如 0-1")]


def _result(result: CheckResult) -> CheckResultItem:
    return CheckResultItem(threshold=result.threshold, base_right=result.base_right, picked_right=result.picked_right)


def _training(view: ClassifierView) -> TrainingItem | None:
    training = view.classifier.training
    if training is None or view.current is None:
        return None
    return TrainingItem(
        trained_at=training.trained_at, train_images=training.train_images, val_images=training.val_images,
        train_boxes=BoxPairItem(base=training.train_boxes.base, picked=training.train_boxes.picked),
        val_boxes=BoxPairItem(base=len(training.val_certainties.base), picked=len(training.val_certainties.picked)),
        current=_result(view.current), table=[_result(result) for result in view.table], warning=view.warning,
    )


def _item(view: ClassifierView) -> ClassifierItem:
    classifier = view.classifier
    return ClassifierItem(
        name=classifier.name, kind=classifier.kind, base_class=classifier.base_class, picked_class=classifier.picked_class,
        enabled=classifier.enabled, threshold=classifier.threshold, min_side=classifier.min_side, flip=classifier.flip,
        created_at=classifier.created_at, problem=view.problem, training=_training(view),
    )


@router.get("", response_model=ClassifierListResponse, summary="有哪些分类器", responses=errors(404, 409))
def list_classifiers(state: StateDep, project: ProjectDep) -> ClassifierListResponse:
    return ClassifierListResponse(
        classifiers=[_item(view) for view in state.box_classifiers.list(project)], training_problem=training_problem()
    )


@router.post(
    "", response_model=ClassifierItem, status_code=201, summary="新建一个分类器",
    description="把一个类别的框分成两类。建好了还要训练才能用。一个类别只能放进一个分类器。", responses=errors(404, 409),
)
def create_classifier(state: StateDep, project: ProjectDep, body: CreateClassifierRequest) -> ClassifierItem:
    return _item(state.box_classifiers.create(project, base_class=body.base_class, picked_class=body.picked_class))


@router.patch(
    "/{name}", response_model=ClassifierItem, summary="改阈值、开关", description="马上生效，不用重新训练。",
    responses=errors(404, 409),
)
def update_classifier(
    state: StateDep, project: ProjectDep, name: ClassifierName, body: UpdateClassifierRequest
) -> ClassifierItem:
    return _item(state.box_classifiers.update(project, name, enabled=body.enabled, threshold=body.threshold))


@router.delete("/{name}", status_code=204, summary="删除分类器", description="标注不受影响。", responses=errors(404, 409))
def delete_classifier(state: StateDep, project: ProjectDep, name: ClassifierName) -> None:
    state.box_classifiers.delete(project, name)


@router.get(
    "/{name}/boxes", response_model=BoxCountsResponse, summary="两个类别各有多少个标好的框",
    description="一批一批地数，只数标好的图片。", responses=errors(404, 409),
)
def count_boxes(
    state: StateDep, project: ProjectDep, name: ClassifierName,
    min_side: Annotated[MinSide | None, Query(description="按多大的最小边数；不写就用分类器自己的")] = None,
) -> BoxCountsResponse:
    used, batches = state.box_classifiers.count_boxes(project, name, min_side)
    return BoxCountsResponse(min_side=used, needed=MIN_BOXES, batches=[
        BatchBoxesItem(
            batch=item.batch,
            base=BoxCountItem(total=item.total.base, large=item.large.base),
            picked=BoxCountItem(total=item.total.picked, large=item.large.picked),
        )
        for item in batches
    ])


@router.post(
    "/{name}/train", response_model=JobItem, status_code=202, summary="训练",
    description="在后台做，做完直接换掉上一次训练出来的，阈值和开关不变。只用标好的图片里够大的框，每批图片的最后两成不训练，留作检验。",
    responses=errors(404, 409, 503),
)
def train_classifier(state: StateDep, project: ProjectDep, name: ClassifierName, body: TrainRequest) -> JobItem:
    return job_item(state.box_classifiers.start_training(
        project, name, keys=body.batches, min_side=body.min_side, flip=body.flip
    ))


@router.get(
    "/{name}/download", summary="下载模型，给别的程序用", description="一个 zip：model.onnx 和说明 model.json。",
    responses=errors(404, 409),
)
def download_classifier(state: StateDep, project: ProjectDep, name: ClassifierName) -> Response:
    data = state.box_classifiers.pack(project, name)
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="classifier_{name}.zip"',
    })
