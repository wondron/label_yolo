from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auto_label, batches, classes, classifiers, exports, images, jobs, projects, system
from app.schemas.common import errors

router = APIRouter(prefix="/api", responses=errors(422, 500))
for module in (system, projects, classes, batches, images, auto_label, classifiers, exports, jobs):
    router.include_router(module.router)
