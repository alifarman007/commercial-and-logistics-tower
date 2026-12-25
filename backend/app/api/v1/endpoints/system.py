import logging

from fastapi import APIRouter, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import SessionDep, SettingsDep
from app.core.errors import one_line
from app.extractors.detect import SUPPORTED_EXTENSIONS
from app.schemas.document import FileTypeInfo, Health, UploadRules

router = APIRouter(tags=["system"])
logger = logging.getLogger(__name__)


@router.get("/health", summary="Is the service working?", responses={503: {"model": Health}})
async def health(request: Request, session: SessionDep, settings: SettingsDep, response: Response) -> Health:
    try:
        await session.execute(text("SELECT 1"))
        database = True
    except (SQLAlchemyError, OSError) as error:
        logger.error("health check: database not reachable: %s", one_line(error))
        database = False
    worker = getattr(request.app.state, "worker", None)
    working = "disabled" if worker is None else "running" if worker.is_running else "stopped"
    healthy = database and working != "stopped"
    if not healthy:
        response.status_code = 503
    return Health(
        status="ok" if healthy else "unavailable",
        database=database,
        worker=working,
        azure_configured=settings.vision_configured,
        model=settings.azure_foundry_deployment,
    )


@router.get("/upload-rules", summary="Accepted file types and limits")
async def upload_rules(settings: SettingsDep) -> UploadRules:
    return UploadRules(
        max_upload_mb=settings.max_upload_mb,
        max_pages=settings.max_pages,
        file_types=[FileTypeInfo(extension=e, label=label) for e, label in SUPPORTED_EXTENSIONS.items()],
    )
