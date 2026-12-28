import pytest
from unittest.mock import Mock

from app.extensions import db
from app.factory import create_app
from app.models import User


@pytest.fixture
def client():
    app = create_app("testing")
    app.extensions["redis"] = Mock()
    app.extensions["redis"].incr.return_value = 1
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.drop_all()


def register_and_activate(client, email="user@example.com", password="correct horse battery"):
    response = client.post("/api/v1/auth/register", json={"email": email, "full_name": "A Customer"})
    assert response.status_code == 202
    action_token = client.application.extensions["test_email_action_tokens"][(email, "SET_PASSWORD")]
    return client.post("/api/v1/auth/set-password", json={"token": action_token, "password": password})


def test_registration_uses_name_email_then_password_link(client):
    response = client.post("/api/v1/auth/register", json={"email": "A@EXAMPLE.COM", "full_name": "A Customer"})

    assert response.status_code == 202
    body = response.get_json()
    assert "access_token" not in body
    assert body["message"] == "If this address can be registered, a password setup link will be sent."
    assert client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "correct horse battery"}).status_code == 403

    action_token = client.application.extensions["test_email_action_tokens"][("a@example.com", "SET_PASSWORD")]
    activated = client.post("/api/v1/auth/set-password", json={"token": action_token, "password": "correct horse battery"})
    assert activated.status_code == 200
    assert activated.get_json()["access_token"] and activated.get_json()["refresh_token"]
    assert activated.get_json()["user"]["email"] == "a@example.com"
    assert "password" not in activated.get_json()["user"]
    assert client.post("/api/v1/auth/set-password", json={"token": action_token, "password": "new password value"}).status_code == 400


def test_duplicate_registration_does_not_disclose_account_state(client):
    assert register_and_activate(client).status_code == 200
    response = client.post("/api/v1/auth/register", json={"email": "user@example.com", "full_name": "A Customer"})
    assert response.status_code == 202
    assert response.get_json()["message"] == "If this address can be registered, a password setup link will be sent."


def test_login_and_protected_profile(client):
    register_and_activate(client)
    login = client.post("/api/v1/auth/login", json={"email": "user@example.com", "password": "correct horse battery"})
    token = login.get_json()["access_token"]

    response = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.get_json()["user"]["email"] == "user@example.com"


def test_invalid_password_and_missing_token_fail(client):
    register_and_activate(client)
    assert client.post("/api/v1/auth/login", json={"email": "user@example.com", "password": "wrong"}).status_code == 401
    assert client.get("/api/v1/users/me").status_code == 401


def test_refresh_rotates_token_and_logout_revokes_new_token(client):
    registered = register_and_activate(client).get_json()
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": registered["refresh_token"]})

    assert refreshed.status_code == 200
    assert refreshed.get_json()["refresh_token"] != registered["refresh_token"]
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": registered["refresh_token"]}).status_code == 401

    new_refresh = refreshed.get_json()["refresh_token"]
    assert client.post("/api/v1/auth/logout", json={"refresh_token": new_refresh}).status_code == 204
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh}).status_code == 401


def test_password_reset_changes_password_and_revokes_sessions(client):
    registered = register_and_activate(client).get_json()
    old_refresh = registered["refresh_token"]
    requested = client.post("/api/v1/auth/password-reset/request", json={"email": "user@example.com"})
    assert requested.status_code == 202
    token = client.application.extensions["test_email_action_tokens"][("user@example.com", "RESET_PASSWORD")]

    reset = client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "password": "a brand new password"})
    assert reset.status_code == 200
    assert client.post("/api/v1/auth/login", json={"email": "user@example.com", "password": "correct horse battery"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "user@example.com", "password": "a brand new password"}).status_code == 200
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401
    assert client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "password": "another new password"}).status_code == 400


def test_login_rate_limit_returns_429(client):
    client.application.extensions["redis"].incr.return_value = 6
    response = client.post("/api/v1/auth/login", json={"email": "user@example.com", "password": "wrong"})

    assert response.status_code == 429
    assert response.get_json()["error"]["code"] == "RATE_LIMITED"


def test_internal_email_lookup_requires_service_token(client):
    denied = client.get("/api/v1/internal/users/1/email")
    assert denied.status_code == 401
    assert denied.get_json()["error"]["code"] == "INTERNAL_AUTHENTICATION_REQUIRED"


def test_internal_email_lookup_returns_active_user(client):
    registered = register_and_activate(client, "internal@example.com").get_json()
    user_id = registered["user"]["id"]
    response = client.get(
        f"/api/v1/internal/users/{user_id}/email",
        headers={"X-Internal-Service-Token": client.application.config["INTERNAL_SERVICE_TOKEN"]},
    )
    assert response.status_code == 200
    assert response.get_json() == {"email": "internal@example.com", "full_name": "A Customer"}
