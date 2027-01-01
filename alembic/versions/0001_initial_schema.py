"""Начальная схема: 6 таблиц, профиль `default` и стартовые данные

Revision ID: 0001
Revises:
Create Date: 2027-01-01
"""
import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Фиксированные идентификаторы стартовых данных: детерминированность нужна, чтобы
# ссылки на профиль `default` не менялись между запусками миграции и в тестах.
DEFAULT_PROFILE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

# Стартовые (встроенные) политики — по одной на каждый встроенный детектор (ADR-002):
# сами детекторы работают всегда, политика задаёт только действие. Категория
# `forbidden_content` определяется пользовательскими правилами, поэтому стартовой не имеет.
STARTER_POLICIES = [
    ("00000000-0000-0000-0000-000000000101", "PII — маскирование", "pii", "mask"),
    ("00000000-0000-0000-0000-000000000102", "Секреты — блокировка", "secret", "block"),
    ("00000000-0000-0000-0000-000000000103", "Prompt injection — блокировка", "injection", "block"),
]

# Справочник типов PII/секретов (BRD §10): display_name, категория, действие по умолчанию.
DETECTION_TYPES = [
    ("ФИО", "PII", "mask"),
    ("Телефон", "PII", "mask"),
    ("E-mail", "PII", "mask"),
    ("Паспорт РФ", "PII", "mask"),
    ("СНИЛС", "PII", "mask"),
    ("ИНН", "PII", "mask"),
    ("Банковская карта", "PII", "mask"),
    ("Адрес", "PII", "mask"),
    ("API-ключ", "Секрет", "block"),
    ("Пароль", "Секрет", "block"),
    ("Токен", "Секрет", "block"),
    ("Строка подключения", "Секрет", "block"),
]


def upgrade() -> None:
    op.create_table(
        "policy_profiles",
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "clients",
        sa.Column("client_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("policy_profiles.profile_id"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    op.create_table(
        "policies",
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("policy_profiles.profile_id"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("rules", postgresql.JSONB(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_policies_category", "policies", ["category"])
    op.create_index("ix_policies_enabled", "policies", ["enabled"])

    op.create_table(
        "detection_types",
        sa.Column("type_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("default_action", sa.Text(), nullable=False),
    )
    op.create_index("ix_detection_types_category", "detection_types", ["category"])

    op.create_table(
        "sessions",
        sa.Column("session_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "client_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clients.client_id"),
            nullable=False,
        ),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("origin", sa.Text(), nullable=False, server_default="user"),
    )
    op.create_index("ix_sessions_client_id", "sessions", ["client_id"])
    op.create_index("ix_sessions_started_at", "sessions", ["started_at"])

    op.create_table(
        "audit_events",
        sa.Column("record_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "timestamp", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sessions.session_id"),
            nullable=True,
        ),
        sa.Column(
            "client_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clients.client_id"),
            nullable=True,
        ),
        sa.Column("decision_type", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("old_value", postgresql.JSONB(), nullable=True),
        sa.Column("new_value", postgresql.JSONB(), nullable=True),
        sa.Column("request_id", sa.Text(), nullable=False),
    )
    op.create_index("ix_audit_events_timestamp", "audit_events", ["timestamp"])
    op.create_index("ix_audit_events_actor", "audit_events", ["actor"])
    op.create_index("ix_audit_events_session_id", "audit_events", ["session_id"])
    op.create_index("ix_audit_events_decision_type", "audit_events", ["decision_type"])
    op.create_index("ix_audit_events_category", "audit_events", ["category"])
    op.create_index("ix_audit_events_request_id", "audit_events", ["request_id"])

    _seed_start_data()


def _seed_start_data() -> None:
    """Заполняет профиль `default`, стартовые политики и справочник типов."""
    bind = op.get_bind()

    bind.execute(
        sa.text("INSERT INTO policy_profiles (profile_id, name) VALUES (:id, :name)"),
        {"id": DEFAULT_PROFILE_ID, "name": "default"},
    )

    for raw_id, name, category, action in STARTER_POLICIES:
        bind.execute(
            sa.text(
                "INSERT INTO policies "
                "(policy_id, profile_id, name, category, action, rules, enabled) "
                "VALUES (:id, :profile_id, :name, :category, :action, CAST(:rules AS jsonb), :enabled)"
            ),
            {
                "id": uuid.UUID(raw_id),
                "profile_id": DEFAULT_PROFILE_ID,
                "name": name,
                "category": category,
                "action": action,
                "rules": "[]",
                "enabled": True,
            },
        )

    for display_name, category, default_action in DETECTION_TYPES:
        bind.execute(
            sa.text(
                "INSERT INTO detection_types (type_id, category, display_name, default_action) "
                "VALUES (:id, :category, :display_name, :default_action)"
            ),
            {
                "id": uuid.uuid4(),
                "category": category,
                "display_name": display_name,
                "default_action": default_action,
            },
        )


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("sessions")
    op.drop_table("detection_types")
    op.drop_table("policies")
    op.drop_table("clients")
    op.drop_table("policy_profiles")
