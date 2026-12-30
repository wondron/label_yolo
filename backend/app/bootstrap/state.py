"""把各部分组装起来。这里不打开、不启动任何东西，见 app.bootstrap.lifespan。"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.session import SessionKeeper
from app.core.settings import Settings
from app.repositories.batches import BatchesRepository
from app.repositories.choices import ChoicesRepository
from app.repositories.classes import ClassesRepository
from app.repositories.classifiers import ClassifiersRepository
from app.repositories.images import ImagesRepository
from app.repositories.label_checks import LabelChecksRepository
from app.repositories.labels import LabelsRepository
from app.repositories.models import ModelsRepository
from app.repositories.places import Places
from app.repositories.projects import ProjectRegistry
from app.services.auto_label import AutoLabel
from app.services.box_classifiers import BoxClassifiers
from app.services.catalog import Catalog
from app.services.export_dataset import ExportDataset
from app.services.import_folder import ImportFolder
from app.services.import_images import ImportImages
from app.services.import_video import ImportVideo
from app.services.label_check import LabelCheck
from app.workers.jobs import JobManager


@dataclass(slots=True)
class ApplicationState:
    settings: Settings
    sessions: SessionKeeper
    places: Places
    projects: ProjectRegistry
    classes: ClassesRepository
    batches: BatchesRepository
    images: ImagesRepository
    labels: LabelsRepository
    jobs: JobManager
    catalog: Catalog
    import_images: ImportImages
    import_video: ImportVideo
    import_folder: ImportFolder
    box_classifiers: BoxClassifiers
    auto_label: AutoLabel
    label_check: LabelCheck
    export_dataset: ExportDataset


def build_state(settings: Settings, sessions: SessionKeeper) -> ApplicationState:
    places = Places(settings.storage.allowed_roots)
    classes = ClassesRepository()
    batches = BatchesRepository()
    images = ImagesRepository()
    labels = LabelsRepository()
    models = ModelsRepository()
    choices = ChoicesRepository()
    jobs = JobManager()
    import_images = ImportImages(batches, images, settings.imports)
    box_classifiers = BoxClassifiers(batches, images, labels, classes, ClassifiersRepository(), jobs, settings.model)
    return ApplicationState(
        settings=settings,
        sessions=sessions,
        places=places,
        projects=ProjectRegistry(settings.storage.data_dir, places),
        classes=classes,
        batches=batches,
        images=images,
        labels=labels,
        jobs=jobs,
        catalog=Catalog(batches, images, labels, jobs),
        import_images=import_images,
        import_video=ImportVideo(batches, images, jobs, settings.imports),
        import_folder=ImportFolder(batches, labels, classes, import_images, jobs, places, settings.imports),
        box_classifiers=box_classifiers,
        auto_label=AutoLabel(batches, images, labels, classes, models, choices, box_classifiers, jobs, settings.model),
        label_check=LabelCheck(
            batches, images, labels, classes, models, choices, box_classifiers, LabelChecksRepository(), jobs, settings.model
        ),
        export_dataset=ExportDataset(batches, images, labels, classes, jobs),
    )
