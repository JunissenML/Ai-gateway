"""Конфигурация Шлюза: чтение переменных окружения через pydantic-settings.

Значения секретов (LLM_API_KEY, JWT_SECRET, хеши паролей) не логируются и не выводятся.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Строки подключения: значения по умолчанию небезопасны, поэтому обязательны.
    # test_database_url нужен только тестам и в проде может отсутствовать.
    database_url: str
    test_database_url: str | None = None

    # Внешний LLM (OpenAI-совместимый). Код добавляет к базовому адресу /chat/completions.
    llm_api_key: str = ""
    llm_api_base_url: str = "https://api.proxyapi.ru/v1"
    llm_model: str = "deepseek/deepseek-v4.1-flash"
    llm_timeout: int = 30

    jwt_secret: str = ""

    admin_username: str = "admin"
    admin_password_hash: str = ""
    auditor_username: str = "auditor"
    auditor_password_hash: str = ""

    demo_mode: bool = False


@lru_cache
def get_settings() -> Settings:
    # Кэш на процесс: настройки читаются один раз при первом обращении.
    return Settings()
