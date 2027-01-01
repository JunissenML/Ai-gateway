"""Тесты GET /health (API-10): 200 при доступной БД, 503 без БД."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.api.deps import get_db_session
from src.config.settings import get_settings
from src.main import app


class _FakeSession:
    """Подменяет сессию БД, чтобы проверить обе ветки /health без реальной БД."""

    def __init__(self, fail: bool) -> None:
        self._fail = fail

    def execute(self, *_args: object, **_kwargs: object) -> None:
        if self._fail:
            raise RuntimeError("БД недоступна")
        return None


def _override(fail: bool):
    def _dependency():
        yield _FakeSession(fail)

    return _dependency


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_health_ok(client: TestClient) -> None:
    app.dependency_overrides[get_db_session] = _override(fail=False)
    try:
        response = client.get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_db_down(client: TestClient) -> None:
    app.dependency_overrides[get_db_session] = _override(fail=True)
    try:
        response = client.get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_health_against_test_database(client: TestClient) -> None:
    """Интеграционная проверка: реальный SELECT 1 к тестовой БД.

    Пропускается, если TEST_DATABASE_URL не задан или тестовая БД недоступна.
    """
    settings = get_settings()
    if not settings.test_database_url:
        pytest.skip("TEST_DATABASE_URL не задан")

    engine = create_engine(
        settings.test_database_url,
        connect_args={"connect_timeout": 5},
    )
    try:
        connection = engine.connect()
        connection.close()
    except Exception as exc:  # noqa: BLE001 — причина только для сообщения skip
        pytest.skip(f"Тестовая БД недоступна: {type(exc).__name__}")

    factory = sessionmaker(bind=engine)

    def _real_db():
        session: Session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = _real_db
    try:
        response = client.get("/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
