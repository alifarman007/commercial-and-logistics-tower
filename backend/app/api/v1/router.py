from fastapi import APIRouter, Depends

from app.api.deps import require_access
from app.api.v1.endpoints import documents, system
from app.schemas.document import ErrorResponse

router = APIRouter(prefix="/api/v1")
router.include_router(system.router)
router.include_router(
    documents.router,
    dependencies=[Depends(require_access)],
    responses={code: {"model": ErrorResponse} for code in (401, 403)},
)
