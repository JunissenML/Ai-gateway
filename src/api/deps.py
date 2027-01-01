"""Зависимости FastAPI, общие для эндпоинтов."""
from collections.abc import Generator

from sqlalchemy.orm import Session

from src.db.base import get_session_factory


def get_db_session() -> Generator[Session, None, None]:
    """Отдаёт сессию БД на время запроса и закрывает её после ответа."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
