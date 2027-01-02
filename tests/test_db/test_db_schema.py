"""Тесты схемы БД и стартовых данных (этап E1).

Часть тестов проверяет метаданные ORM без БД. Интеграционные тесты накатывают
миграции Alembic на тестовую БД и проверяют профиль `default`, стартовые политики
и признак встроенной политики (`is_builtin`, миграция 0002); они пропускаются,
если тестовая БД недоступна (подход принят ещё в E0).
"""
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, ProgrammingError

from src.config.settings import get_settings
from src.db import models  # noqa: F401 — наполняет Base.metadata перед проверками
from src.db.base import Base

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Стартовые политики: три из миграции 0001 (категория на каждый встроенный детектор)
# плюс `forbidden_content` из миграции 0002 и `confidential` из миграции 0003.
STARTER_POLICIES = {
    ("pii", "mask"),
    ("secret", "block"),
    ("injection", "block"),
    ("forbidden_content", "block"),
    ("confidential", "mask"),
}

# Синтетическое ключевое слово стартовой политики `forbidden_content` (миграция 0002).
FORBIDDEN_CONTENT_KEYWORD = "синтетический-запрет"

# Категории справочника типов после миграции 0003 (строчная латиница, SRS §2.6).
DETECTION_TYPE_CATEGORIES = {"pii", "secret", "confidential"}

CONFIDENTIAL_TYPE_NAMES = {"Название компании", "Название проекта"}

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
    """После миграции 0003 в справочнике 14 типов: 12 старых плюс 2 конфиденциальных."""
    with migrated_engine.connect() as connection:
        count = connection.execute(text("SELECT count(*) FROM detection_types")).scalar()
    assert count == 14


def test_detection_type_categories_are_lowercase_latin(migrated_engine: Engine) -> None:
    """0003 привела категории справочника к `pii`/`secret`/`confidential` (латиница)."""
    with migrated_engine.connect() as connection:
        categories = (
            connection.execute(text("SELECT DISTINCT category FROM detection_types"))
            .scalars()
            .all()
        )
    assert set(categories) == DETECTION_TYPE_CATEGORIES
    assert "PII" not in categories and "Секрет" not in categories


def test_confidential_detection_types(migrated_engine: Engine) -> None:
    """Два новых типа конфиденциальных названий: mask и категория confidential."""
    with migrated_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT display_name, category, default_action FROM detection_types "
                "WHERE category = 'confidential'"
            )
        ).all()
    assert {row.display_name for row in rows} == CONFIDENTIAL_TYPE_NAMES
    assert all(row.category == "confidential" and row.default_action == "mask" for row in rows)


def test_confidential_policy_is_builtin_and_enabled(migrated_engine: Engine) -> None:
    """Пятая встроенная политика `confidential` → `mask` с пустыми правилами (SRS §2.7.1)."""
    with migrated_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT action, rules, enabled, is_builtin, profile_id FROM policies "
                "WHERE category = 'confidential'"
            )
        ).one()
    assert row.action == "mask"
    assert row.rules == []
    assert row.enabled is True
    assert row.is_builtin is True
    assert str(row.profile_id) == "00000000-0000-0000-0000-000000000001"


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
    # Откат до 0001 снимает и `forbidden_content` (0002), и `confidential` (0003).
    assert set(rows) == STARTER_POLICIES - {
        ("forbidden_content", "block"),
        ("confidential", "mask"),
    }

    # Повторный накат не должен падать на дубликате первичного ключа стартовой политики.
    command.upgrade(config, "head")
    columns = {c["name"] for c in inspect(migrated_engine).get_columns("policies")}
    assert "is_builtin" in columns


def _insert_audit_event(connection, request_id: str = "req-1") -> None:
    """Вставляет минимальную запись аудита: session_id/client_id nullable."""
    connection.execute(
        text(
            "INSERT INTO audit_events "
            "(record_id, actor, decision_type, category, request_id) "
            "VALUES (:id, 'system', 'pass', 'none', :request_id)"
        ),
        {"id": uuid.uuid4(), "request_id": request_id},
    )


def test_invalid_policy_category_rejected(migrated_engine: Engine) -> None:
    """CHECK `ck_policies_category` отклоняет категорию вне допустимого набора."""
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO policies "
                    "(policy_id, profile_id, name, category, action, rules, enabled, is_builtin) "
                    "VALUES (:id, :profile_id, 'bad', 'неверная', 'mask', "
                    "CAST('[]' AS jsonb), true, false)"
                ),
                {
                    "id": uuid.uuid4(),
                    "profile_id": uuid.UUID("00000000-0000-0000-0000-000000000001"),
                },
            )
        transaction.rollback()


def test_invalid_audit_category_rejected(migrated_engine: Engine) -> None:
    """CHECK `ck_audit_events_category` отклоняет недопустимую категорию аудита."""
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO audit_events "
                    "(record_id, actor, decision_type, category, request_id) "
                    "VALUES (:id, 'system', 'pass', 'неверная', 'req-bad')"
                ),
                {"id": uuid.uuid4()},
            )
        transaction.rollback()


def test_audit_event_update_is_rejected_by_trigger(migrated_engine: Engine) -> None:
    """Триггер запрещает UPDATE по журналу аудита (SRS §2.6)."""
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        _insert_audit_event(connection, request_id="req-update")
        with pytest.raises(ProgrammingError):
            connection.execute(text("UPDATE audit_events SET request_id = 'changed'"))
        transaction.rollback()


def test_audit_event_delete_is_allowed(migrated_engine: Engine) -> None:
    """DELETE по журналу аудита сохранён — он нужен ротации (SRS §2.6)."""
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        _insert_audit_event(connection, request_id="req-delete")
        result = connection.execute(
            text("DELETE FROM audit_events WHERE request_id = 'req-delete'")
        )
        assert result.rowcount == 1
        transaction.rollback()


def test_downgrade_0003_and_reupgrade(migrated_engine: Engine) -> None:
    """Откат 0003 возвращает состояние 0002; повторный накат до head не падает."""
    config = _alembic_config()
    command.downgrade(config, "0002")

    # Политика `confidential` и два типа удалены, категории вернулись к 'PII'/'Секрет'.
    with migrated_engine.connect() as connection:
        policies = connection.execute(text("SELECT category FROM policies")).scalars().all()
        assert "confidential" not in policies
        assert len(policies) == 4
        type_count = connection.execute(text("SELECT count(*) FROM detection_types")).scalar()
        assert type_count == 12
        type_categories = (
            connection.execute(text("SELECT DISTINCT category FROM detection_types"))
            .scalars()
            .all()
        )
        assert set(type_categories) == {"PII", "Секрет"}

    # Триггер и CHECK-ограничения сняты: UPDATE аудита снова проходит.
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        _insert_audit_event(connection, request_id="req-before-reupgrade")
        connection.execute(
            text("UPDATE audit_events SET request_id = 'ok' WHERE request_id = 'req-before-reupgrade'")
        )
        transaction.rollback()

    # Повторный накат восстанавливает head без ошибок (нет дубликатов PK/ограничений).
    command.upgrade(config, "head")
    with migrated_engine.connect() as connection:
        policies = connection.execute(text("SELECT category FROM policies")).scalars().all()
        assert "confidential" in policies
        type_count = connection.execute(text("SELECT count(*) FROM detection_types")).scalar()
        assert type_count == 14
