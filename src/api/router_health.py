"""GET /health — проверка доступности Шлюза (API-10)."""
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.api.deps import get_db_session

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/health")
def health(db: Session = Depends(get_db_session)) -> JSONResponse:
    # Проверяем БД реальным запросом: доступность движка без соединения ничего не значит.
    # Сбой не глушим, а превращаем в 503 (fail-closed): считать Шлюз готовым нельзя.
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("Проверка /health: БД недоступна: %s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ok"})
