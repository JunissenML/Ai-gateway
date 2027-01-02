"""ORM-модели Шлюза (SQLAlchemy 2.x): шесть таблиц модели данных.

Состав колонок строго соответствует ER-модели SRS §2.6 (6 сущностей после ADR-004):
карта маскирования в БД не хранится (ADR-003), правила политик лежат в JSONB-поле `rules`.
Идентификаторы — UUID, создаются приложением (uuid4); для справочных данных миграция
проставляет фиксированные значения.
"""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, false, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


def _uuid_pk() -> Mapped[uuid.UUID]:
    # Первичный ключ UUID генерируется приложением: не тянем расширение pgcrypto в БД.
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class PolicyProfile(Base):
    """Профиль политик; в H1 используется один профиль `default` (ADR-004)."""

    __tablename__ = "policy_profiles"

    profile_id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Client(Base):
    """Клиентское приложение; хранится только SHA-256 хеш svc-токена (НФТ-07)."""

    __tablename__ = "clients"

    client_id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("policy_profiles.profile_id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Policy(Base):
    """Политика ИБ: задаёт действие (mask/block) для категории (ADR-002)."""

    __tablename__ = "policies"

    policy_id: Mapped[uuid.UUID] = _uuid_pk()
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("policy_profiles.profile_id"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    # Пользовательские правила администратора: [{"type": "keyword", "pattern": "..."}] (ADR-004).
    rules: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, index=True, nullable=False, default=True
    )
    # Встроенная (предустановленная) политика создаётся миграцией и неизменяема:
    # API управления политиками отклоняет её правку/выключение/удаление (HTTP 409).
    is_builtin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # onupdate — обновление отметки времени делает ORM при изменении строки;
    # триггер БД для этого не создаётся (SRS §2.6).
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class DetectionType(Base):
    """Справочник типов PII/секретов (BRD §10); предзаполняется миграцией."""

    __tablename__ = "detection_types"

    type_id: Mapped[uuid.UUID] = _uuid_pk()
    category: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    default_action: Mapped[str] = mapped_column(Text, nullable=False)


class GatewaySession(Base):
    """Сеанс «запрос — ответ»; идентификатор создаёт сервер Шлюза."""

    __tablename__ = "sessions"

    session_id: Mapped[uuid.UUID] = _uuid_pk()
    client_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clients.client_id"), index=True, nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, server_default=func.now(), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="user")


class AuditEvent(Base):
    """Запись журнала аудита (BR-14); изменять и удалять записи нельзя."""

    __tablename__ = "audit_events"

    record_id: Mapped[uuid.UUID] = _uuid_pk()
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, server_default=func.now(), nullable=False
    )
    actor: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    # При административных операциях сеанса прокси-запроса нет — связь необязательна.
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sessions.session_id"), index=True, nullable=True
    )
    client_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clients.client_id"), nullable=True
    )
    decision_type: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    category: Mapped[str] = mapped_column(Text, index=True, nullable=False)
    # old_value/new_value хранят конфигурацию политики (policy_change), а не контент.
    old_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    new_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    request_id: Mapped[str] = mapped_column(Text, index=True, nullable=False)
