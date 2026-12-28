"""Release configuration and access boundary regression checks."""
import secrets
from unittest.mock import Mock

import pytest

from app.config import ProductionConfig
from app.factory import create_app


@pytest.fixture()
def release(monkeypatch):
    for key in ("SECRET_KEY", "JWT_SECRET_KEY", "INTERNAL_SERVICE_TOKEN",
                "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
        monkeypatch.setattr(ProductionConfig, key, secrets.token_hex(32))
    for key in ("FRONTEND_URL", "CORS_ORIGIN"):
        monkeypatch.setattr(ProductionConfig, key, "https://tickets.example.org")
    settings = dict(DATABASE_URL="postgresql+psycopg://localhost/release",
                    KAFKA_BOOTSTRAP_SERVERS="kafka:9092", NOTIFICATION_SERVICE_URL="http://notifications:5001",
                    PAYMENT_MODE="TEST", REDIS_URL="redis://localhost/0", SOCKETIO_REDIS_URL="redis://localhost/3",
                    CELERY_BROKER_URL="redis://localhost/1", CELERY_RESULT_BACKEND="redis://localhost/2")
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
        if key != "PAYMENT_MODE":
            monkeypatch.setattr(ProductionConfig, "SQLALCHEMY_DATABASE_URI" if key == "DATABASE_URL" else key, value)
    monkeypatch.setattr(ProductionConfig, "PAYMENT_PROVIDER", "RAZORPAY")
    monkeypatch.setattr(ProductionConfig, "RAZORPAY_KEY_ID", "rzp_test_fixture")
    return ProductionConfig


def test_env_typo():
    with pytest.raises(RuntimeError, match="Unknown APP_ENV"):
        create_app("prodution")


@pytest.mark.parametrize("key,value", [("JWT_SECRET_KEY", "change-me"), ("SECRET_KEY", ""),
    ("INTERNAL_SERVICE_TOKEN", ""), ("RAZORPAY_KEY_ID", "rzp_live_fixture"),
    ("CORS_ORIGIN", "*"), ("RAZORPAY_WEBHOOK_SECRET", ""), ("PAYMENT_PROVIDER", "SIMULATED")])
def test_invalid_release(release, monkeypatch, key, value):
    monkeypatch.setattr(release, key, value)
    with pytest.raises(RuntimeError, match=key):
        create_app("production")


def test_private_responses_and_log_redaction(release, caplog):
    app = create_app("production")
    app.extensions["redis"] = Mock()
    app.extensions["redis"].incr.side_effect = ConnectionError()
    c = app.test_client()
    for path in ("/admin/analytics", "/me/feed", "/internal/users/1/email", "/bookings"):
        response = c.get("/api/v1" + path + "?token=private-query")
        assert response.status_code == 401
        assert response.headers["X-Request-ID"]
        assert "no-store" in response.headers["Cache-Control"]
    assert "private-query" not in caplog.text
    assert c.post("/api/v1/auth/login", json={}).status_code == 503
