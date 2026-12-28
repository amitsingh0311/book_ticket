"""Environment-backed application configuration."""

import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    """Shared defaults. Secrets and dependency URLs are never hard-coded."""

    SECRET_KEY = os.getenv("SECRET_KEY", "development-only-change-me")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "development-only-jwt-secret-change-me-32-bytes")
    ACCESS_TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
    REFRESH_TOKEN_DAYS = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://ticket_app:ticket_app@127.0.0.1:5432/ticket_booking",
    )
    UPSTREAM_CONCURRENCY = max(1, int(os.getenv("UPSTREAM_CONCURRENCY", "10")))
    UPSTREAM_QUEUE_SECONDS = max(0, float(os.getenv("UPSTREAM_QUEUE_SECONDS", "14")))
    DB_CONNECT_TIMEOUT = int(os.getenv("DB_CONNECT_TIMEOUT", "1"))
    SQLALCHEMY_ENGINE_OPTIONS = {
        "connect_args": {"connect_timeout": DB_CONNECT_TIMEOUT},
        "pool_pre_ping": True,
        "pool_timeout": 1,
    }
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    REDIS_SOCKET_TIMEOUT = float(os.getenv("REDIS_SOCKET_TIMEOUT", "0.25"))
    REDIS_SOCKET_CONNECT_TIMEOUT = float(os.getenv("REDIS_SOCKET_CONNECT_TIMEOUT", "0.25"))
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/1")
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/2")
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", "16384"))
    CORS_ORIGIN = os.getenv("CORS_ORIGIN", "http://localhost:5173")
    LOGIN_RATE_LIMIT = int(os.getenv("LOGIN_RATE_LIMIT", "5"))
    HOLD_RATE_LIMIT = int(os.getenv("HOLD_RATE_LIMIT", "20"))
    RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
    EVENT_CACHE_TTL_SECONDS = int(os.getenv("EVENT_CACHE_TTL_SECONDS", "600"))
    SHOW_CACHE_TTL_SECONDS = int(os.getenv("SHOW_CACHE_TTL_SECONDS", "180"))
    SEAT_MAP_CACHE_TTL_SECONDS = int(os.getenv("SEAT_MAP_CACHE_TTL_SECONDS", "5"))
    SOCKETIO_REDIS_URL = os.getenv("SOCKETIO_REDIS_URL", "redis://localhost:6379/3")
    KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    BOOKING_EVENTS_TOPIC = os.getenv("BOOKING_EVENTS_TOPIC", "booking.events.v1")
    PAYMENT_EVENTS_TOPIC = os.getenv("PAYMENT_EVENTS_TOPIC", "payment.events.v1")
    PAYMENT_SERVICE_URL = os.getenv("PAYMENT_SERVICE_URL", "").rstrip("/")
    BOOKING_SERVICE_URL = os.getenv("BOOKING_SERVICE_URL", "").rstrip("/")
    CATALOG_SERVICE_URL = os.getenv("CATALOG_SERVICE_URL", "").rstrip("/")
    EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "smtp").lower()
    INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "local-internal-service-token-change-me")
    NOTIFICATION_SERVICE_URL = os.getenv("NOTIFICATION_SERVICE_URL", "").rstrip("/")
    FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
    EMAIL_ACTION_TOKEN_MINUTES = int(os.getenv("EMAIL_ACTION_TOKEN_MINUTES", "30"))
    PAYMENT_PROVIDER = os.getenv("PAYMENT_PROVIDER", "SIMULATED").upper()
    RAZORPAY_REFUNDS_ENABLED = os.getenv("RAZORPAY_REFUNDS_ENABLED", "false").lower() == "true"
    RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "")
    RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "")
    RAZORPAY_WEBHOOK_SECRET = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")


class DevelopmentConfig(Config):
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"


class TestingConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "TEST_DATABASE_URL", "sqlite:///:memory:"
    )
    SQLALCHEMY_ENGINE_OPTIONS = {}
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")


class ProductionConfig(Config):
    DEBUG = False
    INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "")


CONFIG_BY_ENV = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def validate_production(config):
    """Refuse development fallbacks. Report only setting names, never values."""
    from urllib.parse import urlsplit
    invalid = set()
    secrets = ("SECRET_KEY", "JWT_SECRET_KEY", "INTERNAL_SERVICE_TOKEN")
    for key in secrets:
        value = config[key].strip()
        if len(value) < 32 or "change-me" in value or len(set(value)) < 8:
            invalid.add(key)
    if len({config[k] for k in secrets}) != len(secrets):
        invalid.add("distinct application secrets")
    for key in ("DATABASE_URL", "REDIS_URL", "SOCKETIO_REDIS_URL", "CELERY_BROKER_URL",
                "CELERY_RESULT_BACKEND", "KAFKA_BOOTSTRAP_SERVERS", "NOTIFICATION_SERVICE_URL"):
        if not os.environ.get(key, "").strip():
            invalid.add(key)
    if not config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql+psycopg://"):
        invalid.add("DATABASE_URL")
    origin = urlsplit(config["FRONTEND_URL"])
    if (origin.scheme != "https" or not origin.hostname or origin.username or origin.path
            or origin.query or origin.fragment or config["CORS_ORIGIN"] != config["FRONTEND_URL"]):
        invalid.add("FRONTEND_URL/CORS_ORIGIN")
    if config["PAYMENT_PROVIDER"] != "RAZORPAY":
        invalid.add("PAYMENT_PROVIDER")
    mode = os.getenv("PAYMENT_MODE", "TEST")
    if mode not in ("TEST", "LIVE") or not config["RAZORPAY_KEY_ID"].startswith(f"rzp_{mode.lower()}_"):
        invalid.add("PAYMENT_MODE/RAZORPAY_KEY_ID")
    for key in ("RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
        if not config[key].strip():
            invalid.add(key)
    if invalid:
        raise RuntimeError("Invalid production settings: " + ", ".join(sorted(invalid)))
