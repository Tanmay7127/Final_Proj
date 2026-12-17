from typing import List
import os
import secrets
import sys
from pathlib import Path
from dotenv import load_dotenv
from pydantic_settings import BaseSettings

# Automatically locate and load .env file from root or backend directory
root_env = Path(__file__).resolve().parent.parent / ".env"
backend_env = Path(__file__).resolve().parent / ".env"
if root_env.exists():
    load_dotenv(root_env)
elif backend_env.exists():
    load_dotenv(backend_env)


def _is_truthy(val: str | None) -> bool:
    return (val or "").strip().lower() in {"1", "true", "yes", "on"}


def _is_pytest() -> bool:
    return bool(os.getenv("PYTEST_CURRENT_TEST")) or "pytest" in sys.modules


_DEMO_MODE = _is_truthy(os.getenv("DEMO_MODE", "false"))
_IN_TEST = _is_pytest()

_DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if not _DATABASE_URL:
    if _DEMO_MODE or _IN_TEST:
        _DATABASE_URL = "sqlite:///./krishisetu_demo.db"
    else:
        raise RuntimeError(
            "DATABASE_URL environment variable is required when DEMO_MODE is false."
        )

_SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not _SECRET_KEY:
    if _DEMO_MODE or _IN_TEST:
        _SECRET_KEY = secrets.token_urlsafe(32)
    else:
        raise RuntimeError(
            "SECRET_KEY environment variable is required when DEMO_MODE is false."
        )


class Settings(BaseSettings):
    PROJECT_NAME: str = "Krishisetu - Smart Agricultural Marketplace & Equipment Rental"
    DEMO_MODE: bool = _DEMO_MODE
    DATABASE_URL: str = _DATABASE_URL
    SECRET_KEY: str = _SECRET_KEY
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", str(60 * 24 * 7)))  # 7 days

    # CORS Allowed Origins (comma-separated in env; never "*" with credentials)
    ALLOWED_ORIGINS: str = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:5173")

    # Razorpay Credentials (must be provided via env in production)
    RAZORPAY_KEY_ID: str = os.getenv("RAZORPAY_KEY_ID", "")
    RAZORPAY_KEY_SECRET: str = os.getenv("RAZORPAY_KEY_SECRET", "")

    ENABLE_SCHEDULER: bool = True
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_STARTTLS: bool = True

    # FCFS Rental Window Rules
    BOOKING_CONFIRMATION_HOURS: int = int(os.getenv("BOOKING_CONFIRMATION_HOURS", "24"))

    @property
    def sqlalchemy_database_url(self) -> str:
        url = self.DATABASE_URL
        if url and url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
        return url

    @property
    def cors_origins(self) -> List[str]:
        origins = [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip() and o.strip() != "*"]
        return origins if origins else ["http://localhost:3000", "http://localhost:5173"]

    class Config:
        case_sensitive = True
        extra = "ignore"


settings = Settings()

