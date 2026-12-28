"""HTTP endpoints for the authentication lifecycle."""

from datetime import datetime, timedelta, timezone
import html
import hmac
import json
import secrets
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4

import jwt
from flask import Blueprint, current_app, g, jsonify, request
from pydantic import ValidationError

from app.auth.schemas import EmailRequest, LoginRequest, PasswordActionRequest, RegisterRequest
from app.auth.security import (
    create_token,
    decode_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.extensions import db
from app.models.auth import EmailActionToken, RefreshToken, User
from app.security.rate_limit import enforce_rate_limit

auth_bp = Blueprint("auth", __name__, url_prefix="/api/v1")


def error(code: str, message: str, status: int):
    return jsonify({"error": {"code": code, "message": message}}), status


def token_pair(user: User) -> tuple[str, str]:
    access = create_token(user.id, "access", timedelta(minutes=current_app.config["ACCESS_TOKEN_MINUTES"]))
    refresh = create_token(user.id, "refresh", timedelta(days=current_app.config["REFRESH_TOKEN_DAYS"]))
    db.session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=current_app.config["REFRESH_TOKEN_DAYS"]),
        )
    )
    return access, refresh


def create_email_action(user: User, purpose: str) -> str:
    now = datetime.now(timezone.utc)
    db.session.query(EmailActionToken).filter_by(user_id=user.id, purpose=purpose, used_at=None).update({"used_at": now})
    raw_token = secrets.token_urlsafe(32)
    db.session.add(EmailActionToken(
        id=str(uuid4()), user_id=user.id, token_hash=hash_refresh_token(raw_token), purpose=purpose,
        expires_at=now + timedelta(minutes=current_app.config["EMAIL_ACTION_TOKEN_MINUTES"]),
    ))
    db.session.commit()
    return raw_token


def send_email_action(user: User, purpose: str, raw_token: str) -> None:
    service_url = current_app.config["NOTIFICATION_SERVICE_URL"]
    service_token = current_app.config["INTERNAL_SERVICE_TOKEN"]
    if not service_url or not service_token:
        raise RuntimeError("Account email delivery is not configured")
    action = "set-password" if purpose == "SET_PASSWORD" else "reset-password"
    link = f"{current_app.config['FRONTEND_URL']}/?action={action}&token={quote(raw_token)}"
    if purpose == "SET_PASSWORD":
        subject = "Finish setting up your Tonight account"
        heading = "Your account is waiting"
        detail = "Set a password to finish creating your account."
        button = "Set my password"
    else:
        subject = "Reset your Tonight password"
        heading = "Let’s get you back in"
        detail = "Use this secure link to choose a new password. If you did not request this, you can ignore this email."
        button = "Reset password"
    name = html.escape(user.full_name)
    safe_link = html.escape(link, quote=True)
    text = f"Hi {user.full_name},\n\n{detail}\n\n{link}\n\nThis link expires in {current_app.config['EMAIL_ACTION_TOKEN_MINUTES']} minutes."
    body = {
        "recipient": user.email,
        "subject": subject,
        "text": text,
        "html": (
            "<html><body style='font-family:Arial,sans-serif;background:#f4f2ec;padding:32px'>"
            "<div style='max-width:520px;margin:auto;padding:32px;background:white;border-radius:18px'>"
            f"<p style='color:#bd6846;font-weight:bold'>TONIGHT</p><h1>{heading}, {name}</h1>"
            f"<p>{detail}</p><p><a href='{safe_link}' style='display:inline-block;padding:13px 20px;background:#bd6846;color:white;text-decoration:none;border-radius:9px'>{button}</a></p>"
            f"<p style='color:#68736a;font-size:13px'>This link expires in {current_app.config['EMAIL_ACTION_TOKEN_MINUTES']} minutes. If the button does not work, copy this link: {safe_link}</p>"
            "</div></body></html>"
        ),
    }
    request = Request(
        f"{service_url}/internal/send-email", data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Internal-Service-Token": service_token}, method="POST",
    )
    try:
        with urlopen(request, timeout=5) as response:
            if response.status >= 300:
                raise RuntimeError("Notification service rejected the email")
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError("Could not deliver account email") from exc


def valid_email_action(raw_token: str, purpose: str) -> EmailActionToken | None:
    token = db.session.scalar(db.select(EmailActionToken).where(
        EmailActionToken.token_hash == hash_refresh_token(raw_token),
        EmailActionToken.purpose == purpose,
        EmailActionToken.used_at.is_(None),
    ))
    expiry = token.expires_at.replace(tzinfo=timezone.utc) if token and token.expires_at.tzinfo is None else (token.expires_at if token else None)
    return token if token and expiry > datetime.now(timezone.utc) else None


@auth_bp.post("/auth/register")
def register():
    blocked = enforce_rate_limit("register", current_app.config["LOGIN_RATE_LIMIT"], current_app.config["RATE_LIMIT_WINDOW_SECONDS"])
    if blocked:
        return blocked
    try:
        body = RegisterRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return error("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)

    email = str(body.email).lower()
    user = db.session.scalar(db.select(User).where(User.email == email))
    if user and (user.status != "PENDING_VERIFICATION" or user.password_hash):
        return jsonify({"message": "If this address can be registered, a password setup link will be sent."}), 202
    if not user:
        user = User(email=email, password_hash=None, full_name=body.full_name, status="PENDING_VERIFICATION")
        db.session.add(user)
        db.session.flush()
    raw_token = create_email_action(user, "SET_PASSWORD")
    try:
        send_email_action(user, "SET_PASSWORD", raw_token)
    except RuntimeError:
        current_app.logger.exception("Account setup email delivery failed")
        return error("EMAIL_DELIVERY_FAILED", "We could not send the setup email. Try again shortly.", 503)
    return jsonify({"message": "If this address can be registered, a password setup link will be sent."}), 202


@auth_bp.post("/auth/verification/resend")
def resend_verification():
    blocked = enforce_rate_limit("verification-resend", current_app.config["LOGIN_RATE_LIMIT"], current_app.config["RATE_LIMIT_WINDOW_SECONDS"])
    if blocked:
        return blocked
    try:
        body = EmailRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return error("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)
    user = db.session.scalar(db.select(User).where(User.email == str(body.email).lower()))
    if user and user.status == "PENDING_VERIFICATION" and not user.password_hash:
        raw_token = create_email_action(user, "SET_PASSWORD")
        try:
            send_email_action(user, "SET_PASSWORD", raw_token)
        except RuntimeError:
            return error("EMAIL_DELIVERY_FAILED", "We could not send the setup email. Try again shortly.", 503)
    return jsonify({"message": "If this account needs verification, a setup link has been sent."}), 202


@auth_bp.post("/auth/set-password")
def set_password():
    try:
        body = PasswordActionRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return error("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)
    action = valid_email_action(body.token, "SET_PASSWORD")
    if not action:
        return error("INVALID_OR_EXPIRED_LINK", "This setup link is invalid or expired. Request a new one.", 400)
    user = db.session.get(User, action.user_id)
    if not user or user.status != "PENDING_VERIFICATION":
        return error("INVALID_OR_EXPIRED_LINK", "This setup link is invalid or expired. Request a new one.", 400)
    user.password_hash = hash_password(body.password)
    user.status = "ACTIVE"
    action.used_at = datetime.now(timezone.utc)
    access, refresh = token_pair(user)
    db.session.commit()
    return jsonify({"user": user_response(user), "access_token": access, "refresh_token": refresh}), 200


@auth_bp.post("/auth/password-reset/request")
def request_password_reset():
    blocked = enforce_rate_limit("password-reset", current_app.config["LOGIN_RATE_LIMIT"], current_app.config["RATE_LIMIT_WINDOW_SECONDS"])
    if blocked:
        return blocked
    try:
        body = EmailRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return error("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)
    user = db.session.scalar(db.select(User).where(User.email == str(body.email).lower()))
    if user and user.status == "ACTIVE":
        raw_token = create_email_action(user, "RESET_PASSWORD")
        try:
            send_email_action(user, "RESET_PASSWORD", raw_token)
        except RuntimeError:
            return error("EMAIL_DELIVERY_FAILED", "We could not send the reset email. Try again shortly.", 503)
    return jsonify({"message": "If an account exists for that address, a password reset link has been sent."}), 202


@auth_bp.post("/auth/password-reset/confirm")
def confirm_password_reset():
    try:
        body = PasswordActionRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return error("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)
    action = valid_email_action(body.token, "RESET_PASSWORD")
    if not action:
        return error("INVALID_OR_EXPIRED_LINK", "This reset link is invalid or expired. Request a new one.", 400)
    user = db.session.get(User, action.user_id)
    if not user or user.status != "ACTIVE":
        return error("INVALID_OR_EXPIRED_LINK", "This reset link is invalid or expired. Request a new one.", 400)
    user.password_hash = hash_password(body.password)
    action.used_at = datetime.now(timezone.utc)
    for refresh_token in db.session.scalars(db.select(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))):
        refresh_token.revoked_at = datetime.now(timezone.utc)
    db.session.commit()
    return jsonify({"message": "Password updated. Sign in with your new password."}), 200


@auth_bp.post("/auth/login")
def login():
    blocked = enforce_rate_limit("login", current_app.config["LOGIN_RATE_LIMIT"], current_app.config["RATE_LIMIT_WINDOW_SECONDS"])
    if blocked:
        return blocked
    try:
        body = LoginRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return error("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)

    user = db.session.scalar(db.select(User).where(User.email == str(body.email).lower()))
    if user and user.status == "PENDING_VERIFICATION":
        return error("EMAIL_NOT_VERIFIED", "Open the password setup link we emailed you before signing in.", 403)
    if not user or user.status != "ACTIVE" or not user.password_hash or not verify_password(user.password_hash, body.password):
        return error("INVALID_CREDENTIALS", "Email or password is incorrect.", 401)

    access, refresh = token_pair(user)
    db.session.commit()
    return jsonify({"user": user_response(user), "access_token": access, "refresh_token": refresh}), 200


@auth_bp.post("/auth/refresh")
def refresh():
    token = (request.get_json(silent=True) or {}).get("refresh_token")
    if not token:
        return error("INVALID_REFRESH_TOKEN", "A refresh token is required.", 401)
    try:
        payload = decode_token(token, "refresh")
    except jwt.InvalidTokenError:
        return error("INVALID_REFRESH_TOKEN", "The refresh token is invalid or expired.", 401)

    record = db.session.scalar(db.select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token)))
    expires_at = record.expires_at.replace(tzinfo=timezone.utc) if record and record.expires_at.tzinfo is None else (record.expires_at if record else None)
    if not record or record.revoked_at or expires_at <= datetime.now(timezone.utc):
        return error("INVALID_REFRESH_TOKEN", "The refresh token is revoked or expired.", 401)
    user = db.session.get(User, int(payload["sub"]))
    if not user or user.status != "ACTIVE":
        return error("INVALID_REFRESH_TOKEN", "The user session is no longer active.", 401)

    record.revoked_at = datetime.now(timezone.utc)
    access, new_refresh = token_pair(user)
    db.session.commit()
    return jsonify({"access_token": access, "refresh_token": new_refresh}), 200


@auth_bp.post("/auth/logout")
def logout():
    token = (request.get_json(silent=True) or {}).get("refresh_token")
    if token:
        record = db.session.scalar(db.select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token)))
        if record and not record.revoked_at:
            record.revoked_at = datetime.now(timezone.utc)
            db.session.commit()
    return "", 204


def require_access_token():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return error("AUTHENTICATION_REQUIRED", "A bearer access token is required.", 401)
    try:
        payload = decode_token(header[7:], "access")
    except jwt.InvalidTokenError:
        return error("INVALID_ACCESS_TOKEN", "The access token is invalid or expired.", 401)
    user = db.session.get(User, int(payload["sub"]))
    if not user or user.status != "ACTIVE":
        return error("INVALID_ACCESS_TOKEN", "The user session is no longer active.", 401)
    g.current_user = user
    return None


def require_admin():
    """Authenticate staff. Each endpoint must also enforce venue scope."""
    failure = require_access_token()
    if failure:
        return failure
    if g.current_user.role not in ("SUPER_ADMIN", "VENUE_ADMIN"):
        return error("ADMIN_REQUIRED", "Administrator access is required.", 403)
    return None


@auth_bp.get("/users/me")
def me():
    failure = require_access_token()
    if failure:
        return failure
    from app.models.catalogue import Assignment
    data = user_response(g.current_user)
    data["venue_ids"] = list(db.session.scalars(db.select(Assignment.venue_id).where(Assignment.user_id == g.current_user.id)))
    return jsonify({"user": data}), 200


@auth_bp.get("/internal/users/<int:user_id>/email")
def internal_user_email(user_id: int):
    """Private service-to-service lookup used by the notification consumer."""
    supplied = request.headers.get("X-Internal-Service-Token", "")
    expected = current_app.config["INTERNAL_SERVICE_TOKEN"]
    if not expected or not hmac.compare_digest(supplied, expected):
        return error("INTERNAL_AUTHENTICATION_REQUIRED", "A valid internal service token is required.", 401)
    user = db.session.get(User, user_id)
    if not user or user.status != "ACTIVE":
        return error("USER_NOT_FOUND", "User not found.", 404)
    return jsonify({"email": user.email, "full_name": user.full_name}), 200


def user_response(user: User) -> dict:
    return {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role}
