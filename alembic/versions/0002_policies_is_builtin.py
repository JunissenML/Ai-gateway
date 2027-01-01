"""Признак встроенной политики и стартовая политика `forbidden_content`

Revision ID: 0002
Revises: 0001
Create Date: 2027-01-01

Миграция 0001 не меняется: колонка `is_builtin` добавляется здесь, а её значения
для уже созданных стартовых политик проставляются по их фиксированным идентификаторам.
Признак нужен, чтобы API управления политиками (API-05…API-07) отличал встроенные
политики от пользовательских и отклонял их изменение/выключение/удаление с HTTP 409.
Кроме того, добавляется стартовая политика `forbidden_content`: категория определяется
ключевыми словами администратора, поэтому образец правила задаётся сразу — одним
синтетическим ключевым словом (данные в проекте только синтетические).
"""
import json
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Идентификатор профиля `default` из миграции 0001: стартовая политика принадлежит ему.
DEFAULT_PROFILE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

# Идентификаторы стартовых политик миграции 0001 — помечаются встроенными именно они
# (не по категории: пользовательская политика с той же категорией остаётся изменяемой).
BUILTIN_POLICY_IDS = [
    uuid.UUID("00000000-0000-0000-0000-000000000101"),  # pii — mask
    uuid.UUID("00000000-0000-0000-0000-000000000102"),  # secret — block
    uuid.UUID("00000000-0000-0000-0000-000000000103"),  # injection — block
]

FORBIDDEN_CONTENT_POLICY_ID = uuid.UUID("00000000-0000-0000-0000-000000000104")

# Синтетическое ключевое слово-образец: демонстрирует работу категории и служит
# в тестах; реальные слова администратор задаёт через API-04.
FORBIDDEN_CONTENT_KEYWORD = "синтетический-запрет"


def upgrade() -> None:
    # server_default нужен, чтобы колонка NOT NULL добавилась к непустой таблице;
    # для пользовательских политик значение по умолчанию остаётся false.
    op.add_column(
        "policies",
        sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    bind = op.get_bind()

    for policy_id in BUILTIN_POLICY_IDS:
        bind.execute(
            sa.text("UPDATE policies SET is_builtin = true WHERE policy_id = :id"),
            {"id": policy_id},
        )

    bind.execute(
        sa.text(
            "INSERT INTO policies "
            "(policy_id, profile_id, name, category, action, rules, enabled, is_builtin) "
            "VALUES (:id, :profile_id, :name, :category, :action, "
            "CAST(:rules AS jsonb), :enabled, :is_builtin)"
        ),
        {
            "id": FORBIDDEN_CONTENT_POLICY_ID,
            "profile_id": DEFAULT_PROFILE_ID,
            "name": "Запрещённый контент — блокировка",
            "category": "forbidden_content",
            "action": "block",
            "rules": json.dumps(
                [{"type": "keyword", "pattern": FORBIDDEN_CONTENT_KEYWORD}],
                ensure_ascii=False,
            ),
            "enabled": True,
            "is_builtin": True,
        },
    )


def downgrade() -> None:
    # Стартовую политику удаляем: без этого повторный upgrade(0002) упёрся бы
    # в дубликат первичного ключа.
    op.get_bind().execute(
        sa.text("DELETE FROM policies WHERE policy_id = :id"),
        {"id": FORBIDDEN_CONTENT_POLICY_ID},
    )
    op.drop_column("policies", "is_builtin")
