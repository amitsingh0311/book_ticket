import pytest


@pytest.fixture(autouse=True)
def capture_auth_emails(monkeypatch):
    """Keep auth-flow tests offline while exposing generated one-time links."""
    from flask import current_app
    from app.auth import routes

    def capture(user, purpose, raw_token):
        current_app.extensions.setdefault("test_email_action_tokens", {})[(user.email, purpose)] = raw_token

    monkeypatch.setattr(routes, "send_email_action", capture)
