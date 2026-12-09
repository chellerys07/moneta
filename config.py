import os
import secrets
from datetime import timedelta


class Config:
    # Local development gets a temporary random key if SECRET_KEY is not set.
    # Set SECRET_KEY explicitly for a stable local session and always in production.
    ENVIRONMENT = os.environ.get("MONETA_ENV", "development").strip().lower()
    IS_PRODUCTION = ENVIRONMENT == "production"

    SECRET_KEY = os.environ.get("SECRET_KEY")
    if not SECRET_KEY:
        if IS_PRODUCTION:
            raise RuntimeError(
                "SECRET_KEY must be set when MONETA_ENV=production. "
                "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        SECRET_KEY = secrets.token_hex(32)

    DATABASE_URL = os.environ.get("DATABASE_URL")

    if DATABASE_URL:
        if DATABASE_URL.startswith("postgres://"):
            DATABASE_URL = DATABASE_URL.replace(
                "postgres://", "postgresql+psycopg://", 1
            )
        elif DATABASE_URL.startswith("postgresql://"):
            DATABASE_URL = DATABASE_URL.replace(
                "postgresql://", "postgresql+psycopg://", 1
            )

    SQLALCHEMY_DATABASE_URI = DATABASE_URL or "sqlite:///moneta.db"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Session-cookie protections. Secure cookies are enabled over HTTPS in production.
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    SESSION_REFRESH_EACH_REQUEST = True

    DEBUG = not IS_PRODUCTION and os.environ.get("MONETA_DEBUG", "1") == "1"
