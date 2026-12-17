import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_config_refuses_start_without_secrets_when_demo_mode_false():
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("SECRET_KEY", None)
    env.pop("PYTEST_CURRENT_TEST", None)
    env["DEMO_MODE"] = "false"

    result = subprocess.run(
        [sys.executable, "-c", "import backend.config"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "DATABASE_URL" in result.stderr or "SECRET_KEY" in result.stderr


def test_config_refuses_start_without_secret_key_when_demo_mode_false():
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///./test_temp.db"
    env.pop("SECRET_KEY", None)
    env.pop("PYTEST_CURRENT_TEST", None)
    env["DEMO_MODE"] = "false"

    result = subprocess.run(
        [sys.executable, "-c", "import backend.config"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "SECRET_KEY" in result.stderr


def test_config_allows_sqlite_in_demo_mode():
    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env.pop("SECRET_KEY", None)
    env.pop("PYTEST_CURRENT_TEST", None)
    env["DEMO_MODE"] = "true"

    result = subprocess.run(
        [sys.executable, "-c", "from backend.config import settings; assert settings.DEMO_MODE; assert settings.DATABASE_URL.startswith('sqlite')"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_cors_origins_never_wildcard():
    from backend.config import settings
    assert "*" not in settings.cors_origins
    assert "http://localhost:3000" in settings.cors_origins
    assert "http://localhost:5173" in settings.cors_origins


def test_seed_refuses_when_demo_mode_false():
    env = os.environ.copy()
    env["DATABASE_URL"] = "sqlite:///./test_seed_refuse.db"
    env["SECRET_KEY"] = "test-secret-key-for-seed-check"
    env.pop("PYTEST_CURRENT_TEST", None)
    env["DEMO_MODE"] = "false"

    result = subprocess.run(
        [sys.executable, "-m", "backend.seed"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "DEMO_MODE" in result.stderr


def test_app_health_with_lifespan():
    from fastapi.testclient import TestClient
    from backend.main import app

    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "healthy"


def test_postgres_urls_use_installed_driver(monkeypatch):
    from backend.config import settings
    for prefix in ("postgres://", "postgresql://", "postgresql+psycopg2://"):
        monkeypatch.setattr(settings, "DATABASE_URL", prefix + "localhost/test")
        assert settings.sqlalchemy_database_url == "postgresql+psycopg2://localhost/test"
