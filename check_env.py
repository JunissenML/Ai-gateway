"""Проверка окружения H1. Запуск из корня проекта в активированном .venv: python check_env.py"""
import importlib
import importlib.metadata
import shutil
import sys

failed = False


def report(ok: bool, text: str) -> None:
    global failed
    failed = failed or not ok
    print(f"[{'OK' if ok else 'FAIL'}] {text}")


report(sys.version_info >= (3, 12), f"Python {sys.version.split()[0]}")
report(sys.prefix != sys.base_prefix, "Виртуальное окружение активировано")

for name in ("fastapi", "uvicorn", "pydantic", "pydantic_settings", "httpx", "sqlalchemy",
             "psycopg", "alembic", "natasha", "cryptography", "bcrypt", "jwt",
             "streamlit", "pytest", "locust"):
    # locust импортируем только по метаданным: его импорт патчит стандартную библиотеку
    try:
        if name == "locust":
            importlib.metadata.version(name)
        else:
            importlib.import_module(name)
        report(True, f"пакет {name}")
    except Exception as exc:
        report(False, f"пакет {name}: {type(exc).__name__}: {exc}")

try:
    from natasha import AddrExtractor, Doc, MorphVocab, NewsEmbedding, NewsNERTagger, Segmenter

    doc = Doc("Иван Петров живёт в Москве.")
    doc.segment(Segmenter())
    doc.tag_ner(NewsNERTagger(NewsEmbedding()))
    found = [(span.type, span.text) for span in doc.spans]
    report(any(kind == "PER" for kind, _ in found), f"Natasha NER: {found}")
    list(AddrExtractor(MorphVocab())("ул. Ленина, д. 5"))
    report(True, "Natasha: разбор адресов и морфология")
except Exception as exc:
    report(False, f"Natasha: {type(exc).__name__}: {exc}")

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
    from sqlalchemy import create_engine, text

    class Settings(BaseSettings):
        model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
        database_url: str

    engine = create_engine(Settings().database_url, connect_args={"connect_timeout": 5})
    with engine.connect() as conn:
        version = conn.execute(text("show server_version")).scalar_one()
    report(True, f"PostgreSQL {version}")
except Exception as exc:
    report(False, f"PostgreSQL: {type(exc).__name__}: {str(exc).splitlines()[0]}")

free_gb = shutil.disk_usage(".").free / 1024**3
report(free_gb >= 10, f"Свободно на диске: {free_gb:.0f} ГБ")

print("\nОкружение готово." if not failed else "\nЕсть ошибки, см. строки FAIL.")
sys.exit(1 if failed else 0)
