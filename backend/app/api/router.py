from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auto_label, batches, classes, classifiers, exports, images, jobs, label_check, projects, system
from app.schemas.common import errors

router = APIRouter(prefix="/api", responses=errors(422, 500))
for module in (system, projects, classes, batches, images, auto_label, classifiers, label_check, exports, jobs):
    router.include_router(module.router)
