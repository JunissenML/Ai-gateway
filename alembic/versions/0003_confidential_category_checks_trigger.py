"""Категория `confidential`, ограничения CHECK и защита журнала аудита

Revision ID: 0003
Revises: 0002
Create Date: 2027-01-02

Миграция 0001 задала значения `detection_types.category` как `'PII'`/`'Секрет'`,
а SRS §2.6/§2.7.1 требует строчную латиницу (`pii`/`secret`/`confidential`) — иначе
CHECK на колонку не наложится, поэтому сначала приводим данные, затем ограничения.
Здесь же добавляется пятая встроенная политика `confidential` → `mask`, два новых
типа справочника, ограничения CHECK на допустимые значения полей, триггер запрета
UPDATE по `audit_events` (DELETE сохранён для ротации) и автоматическое обновление
`policies.updated_at` (реализуется ORM-механизмом `onupdate`, а не триггером БД).
"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Идентификатор профиля `default` из миграции 0001: новая политика принадлежит ему.
DEFAULT_PROFILE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

# Пятая встроенная политика: конфиденциальные названия маскируются (SRS §2.7.1).
CONFIDENTIAL_POLICY_ID = uuid.UUID("00000000-0000-0000-0000-000000000105")

# Два новых типа справочника: фиксированные идентификаторы (префикс ...02xx) дают
# детерминированные ожидания в тестах, как и у стартовых данных миграций 0001/0002.
CONFIDENTIAL_TYPES = [
    ("00000000-0000-0000-0000-000000000201", "Название компании"),
    ("00000000-0000-0000-0000-000000000202", "Название проекта"),
]

# Соответствие старых значений категорий справочника (миграция 0001) новым (SRS §2.6).
CATEGORY_RENAMES_UP = [("PII", "pii"), ("Секрет", "secret")]

# Имена CHECK-ограничений вынесены в константы: downgrade снимает ровно их.
CHECK_CONSTRAINTS = [
    (
        "ck_policies_action",
        "policies",
        "action IN ('mask', 'block')",
    ),
    (
        "ck_detection_types_default_action",
        "detection_types",
        "default_action IN ('mask', 'block')",
    ),
    (
        "ck_policies_category",
        "policies",
        "category IN ('pii', 'secret', 'injection', 'forbidden_content', 'confidential')",
    ),
    (
        "ck_detection_types_category",
        "detection_types",
        "category IN ('pii', 'secret', 'confidential')",
    ),
    (
        "ck_audit_events_category",
        "audit_events",
        "category IN ('pii', 'secret', 'injection', 'forbidden_content', "
        "'confidential', 'none')",
    ),
    (
        "ck_audit_events_decision_type",
        "audit_events",
        "decision_type IN ('pass', 'masked', 'blocked', 'unavailable', 'error', "
        "'policy_change')",
    ),
    (
        "ck_audit_events_actor",
        "audit_events",
        "actor IN ('client', 'policy_admin', 'auditor', 'system')",
    ),
]

# Защита журнала аудита: UPDATE запрещён на уровне СУБД (BR-14, SRS §2.6).
# DELETE намеренно не блокируется — он нужен штатной ротации.
FUNCTION_NAME = "audit_events_forbid_update"
TRIGGER_NAME = "trg_audit_events_forbid_update"

CREATE_FUNCTION_SQL = f"""
CREATE OR REPLACE FUNCTION {FUNCTION_NAME}() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'UPDATE по журналу аудита запрещён: записи неизменяемы';
END;
$$ LANGUAGE plpgsql;
"""

CREATE_TRIGGER_SQL = f"""
CREATE TRIGGER {TRIGGER_NAME}
    BEFORE UPDATE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION {FUNCTION_NAME}();
"""


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Приводим существующие значения категорий справочника к строчной латинице
    #    до наложения CHECK (иначе ограничение не наложится на старые строки).
    for old_value, new_value in CATEGORY_RENAMES_UP:
        bind.execute(
            sa.text("UPDATE detection_types SET category = :new WHERE category = :old"),
            {"new": new_value, "old": old_value},
        )

    # 2. Два новых типа конфиденциальных названий (SRS §2.7.1).
    for raw_id, display_name in CONFIDENTIAL_TYPES:
        bind.execute(
            sa.text(
                "INSERT INTO detection_types (type_id, category, display_name, default_action) "
                "VALUES (:id, 'confidential', :display_name, 'mask')"
            ),
            {"id": uuid.UUID(raw_id), "display_name": display_name},
        )

    # 3. Пятая встроенная политика `confidential` → `mask` с пустыми правилами.
    bind.execute(
        sa.text(
            "INSERT INTO policies "
            "(policy_id, profile_id, name, category, action, rules, enabled, is_builtin) "
            "VALUES (:id, :profile_id, :name, 'confidential', 'mask', "
            "CAST('[]' AS jsonb), :enabled, :is_builtin)"
        ),
        {
            "id": CONFIDENTIAL_POLICY_ID,
            "profile_id": DEFAULT_PROFILE_ID,
            "name": "Конфиденциальные названия — маскирование",
            "enabled": True,
            "is_builtin": True,
        },
    )

    # 4. Ограничения CHECK на допустимые значения полей (SRS §2.6).
    for name, table, condition in CHECK_CONSTRAINTS:
        op.create_check_constraint(name, table, condition)

    # 5. Триггер запрета UPDATE по журналу аудита.
    op.execute(CREATE_FUNCTION_SQL)
    op.execute(CREATE_TRIGGER_SQL)


def downgrade() -> None:
    # Снимаем триггер и функцию защиты журнала.
    op.execute(f"DROP TRIGGER {TRIGGER_NAME} ON audit_events")
    op.execute(f"DROP FUNCTION {FUNCTION_NAME}()")

    # Снимаем CHECK-ограничения до правки данных, которое им противоречит.
    for name, table, _condition in CHECK_CONSTRAINTS:
        op.drop_constraint(name, table, type_="check")

    bind = op.get_bind()

    # Удаляем добавленные политику и типы (иначе повторный upgrade упрётся в PK).
    bind.execute(
        sa.text("DELETE FROM policies WHERE policy_id = :id"),
        {"id": CONFIDENTIAL_POLICY_ID},
    )
    for raw_id, _display_name in CONFIDENTIAL_TYPES:
        bind.execute(
            sa.text("DELETE FROM detection_types WHERE type_id = :id"),
            {"id": uuid.UUID(raw_id)},
        )

    # Возвращаем старые значения категорий справочника — состояние миграции 0001.
    for old_value, new_value in CATEGORY_RENAMES_UP:
        bind.execute(
            sa.text("UPDATE detection_types SET category = :old WHERE category = :new"),
            {"new": new_value, "old": old_value},
        )
