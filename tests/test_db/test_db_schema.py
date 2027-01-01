"""Тесты схемы БД и стартовых данных (этап E1).

Часть тестов проверяет метаданные ORM без БД. Интеграционные тесты накатывают
миграции Alembic на тестовую БД и проверяют профиль `default`, стартовые политики
и признак встроенной политики (`is_builtin`, миграция 0002); они пропускаются,
если тестовая БД недоступна (подход принят ещё в E0).
"""
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

from src.config.settings import get_settings
from src.db import models  # noqa: F401 — наполняет Base.metadata перед проверками
from src.db.base import Base

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Стартовые политики: три из миграции 0001 (категория на каждый встроенный детектор)
# плюс `forbidden_content` из миграции 0002.
STARTER_POLICIES = {
    ("pii", "mask"),
    ("secret", "block"),
    ("injection", "block"),
    ("forbidden_content", "block"),
}

# Синтетическое ключевое слово стартовой политики `forbidden_content` (миграция 0002).
FORBIDDEN_CONTENT_KEYWORD = "синтетический-запрет"

EXPECTED_COLUMNS = {
    "clients": {"client_id", "name", "token_hash", "profile_id", "created_at"},
    "policy_profiles": {"profile_id", "name", "created_at"},
    "policies": {
        "policy_id",
        "profile_id",
        "name",
        "category",
        "action",
        "rules",
        "enabled",
        "is_builtin",
        "updated_at",
    },
    "detection_types": {"type_id", "category", "display_name", "default_action"},
    "sessions": {"session_id", "client_id", "started_at", "ended_at", "origin"},
    "audit_events": {
        "record_id",
        "timestamp",
        "actor",
        "session_id",
        "client_id",
        "decision_type",
        "category",
        "old_value",
        "new_value",
        "request_id",
    },
}


def test_metadata_has_six_tables() -> None:
    assert set(Base.metadata.tables) == set(EXPECTED_COLUMNS)


def test_columns_match_data_model() -> None:
    for table, expected in EXPECTED_COLUMNS.items():
        actual = set(Base.metadata.tables[table].columns.keys())
        assert actual == expected, f"{table}: {actual} != {expected}"


def test_policy_is_builtin_is_not_null_with_false_default() -> None:
    """Пользовательская политика по умолчанию не встроенная (миграция 0002)."""
    column = Base.metadata.tables["policies"].columns["is_builtin"]
    assert column.nullable is False
    assert column.default is not None and column.default.arg is False


def _test_engine() -> Engine:
    """Возвращает движок тестовой БД или пропускает тест, если она недоступна."""
    settings = get_settings()
    if not settings.test_database_url:
        pytest.skip("TEST_DATABASE_URL не задан")
    engine = create_engine(settings.test_database_url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 — причина только для сообщения skip
        pytest.skip(f"Тестовая БД недоступна: {type(exc).__name__}")
    return engine


def _alembic_config() -> Config:
    """Конфигурация Alembic, нацеленная на тестовую БД."""
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    # ConfigParser воспринимает знак % как подстановку — экранируем его в URL.
    url = get_settings().test_database_url
    assert url is not None  # вызывается только после _test_engine()
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


@pytest.fixture
def migrated_engine() -> Engine:
    """Накатывает миграции на тестовую БД и отдаёт движок для проверок."""
    engine = _test_engine()
    command.upgrade(_alembic_config(), "head")
    return engine


def test_migration_creates_all_tables(migrated_engine: Engine) -> None:
    tables = set(inspect(migrated_engine).get_table_names())
    assert set(EXPECTED_COLUMNS) <= tables


def test_migration_creates_default_profile(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        names = connection.execute(text("SELECT name FROM policy_profiles")).scalars().all()
    assert "default" in names


def test_migration_creates_starter_policies(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        rows = connection.execute(text("SELECT category, action FROM policies")).all()
    assert set(rows) == STARTER_POLICIES


def test_migration_fills_detection_types(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        count = connection.execute(text("SELECT count(*) FROM detection_types")).scalar()
    assert count == 12


def test_starter_policies_are_builtin(migrated_engine: Engine) -> None:
    """Миграция 0002 помечает встроенными все стартовые политики и только их."""
    with migrated_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT category, action, is_builtin FROM policies")
        ).all()
    assert {(row.category, row.action) for row in rows} == STARTER_POLICIES
    assert all(row.is_builtin for row in rows)


def test_builtin_forbidden_content_policy(migrated_engine: Engine) -> None:
    """Стартовая политика forbidden_content: block, синтетическое ключевое слово."""
    with migrated_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT action, rules, enabled, is_builtin FROM policies "
                "WHERE category = 'forbidden_content'"
            )
        ).one()
    assert row.action == "block"
    assert row.enabled is True
    assert row.is_builtin is True
    assert row.rules == [{"type": "keyword", "pattern": FORBIDDEN_CONTENT_KEYWORD}]


def test_is_builtin_column_defaults_to_false(migrated_engine: Engine) -> None:
    """Новая политика без явного признака — пользовательская, а не встроенная."""
    column = next(
        column
        for column in inspect(migrated_engine).get_columns("policies")
        if column["name"] == "is_builtin"
    )
    assert column["nullable"] is False
    assert column["default"] == "false"


def test_downgrade_0002_removes_column_and_starter_policy(migrated_engine: Engine) -> None:
    """Откат 0002 возвращает схему к 0001 и остаётся обратимым для повторного наката."""
    config = _alembic_config()
    command.downgrade(config, "0001")
    columns = {c["name"] for c in inspect(migrated_engine).get_columns("policies")}
    assert "is_builtin" not in columns
    with migrated_engine.connect() as connection:
        rows = connection.execute(text("SELECT category, action FROM policies")).all()
    assert set(rows) == STARTER_POLICIES - {("forbidden_content", "block")}

    # Повторный накат не должен падать на дубликате первичного ключа стартовой политики.
    command.upgrade(config, "head")
    columns = {c["name"] for c in inspect(migrated_engine).get_columns("policies")}
    assert "is_builtin" in columns
