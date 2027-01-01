"""Подключение к БД: движок SQLAlchemy и фабрика сессий.

Организовано лениво (через lru_cache), чтобы импорт модуля и создание приложения
не требовали доступной БД: соединение открывается только при первом запросе.
"""
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src.config.settings import get_settings


class Base(DeclarativeBase):
    """Базовый класс ORM-моделей SQLAlchemy 2.x.

    Через Base.metadata Alembic строит миграции и узнаёт полный список таблиц.
    """


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    # pool_pre_ping отбрасывает мёртвые соединения из пула; connect_timeout не даёт
    # запросу висеть, если БД недоступна — /health должен быстро вернуть 503.
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)
