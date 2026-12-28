"""Concurrency-safe seat hold endpoint."""

from decimal import Decimal
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

from flask import Blueprint, current_app, jsonify, request, g
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import IntegrityError

from app.auth.routes import require_access_token
from app.common.cache import cache_delete
from app.extensions import db
from app.models import HoldItem, IdempotencyRecord, SeatHold, Show, ShowSeat
from app.security.rate_limit import enforce_rate_limit
from app.realtime import publish_seat_status

holds_bp = Blueprint("holds", __name__, url_prefix="/api/v1")


class HoldRequest(BaseModel):
    expected_total: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    show_seat_ids: list[int] = Field(min_length=1, max_length=10)


def failure(code: str, message: str, status: int, details: dict | None = None):
    body = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return jsonify(body), status


def canonical_hash(body: HoldRequest) -> str:
    encoded = json.dumps(sorted(set(body.show_seat_ids)), separators=(",", ":"))
    return sha256(encoded.encode()).hexdigest()


def as_utc(value: datetime) -> datetime:
    """SQLite drops timezone metadata; normalize it before time comparisons."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def hold_response(hold: SeatHold) -> dict:
    return {
        "hold_id": hold.id,
        "show_id": hold.show_id,
        "status": hold.status,
        "expires_at": as_utc(hold.expires_at).isoformat(),
        "show_seat_ids": [item.show_seat_id for item in hold.items],
        "total": str(sum((item.price for item in hold.items), start=0)),
    }


@holds_bp.post("/shows/<int:show_id>/holds")
def create_hold(show_id: int):
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    blocked = enforce_rate_limit("hold", current_app.config["HOLD_RATE_LIMIT"], current_app.config["RATE_LIMIT_WINDOW_SECONDS"], identity=f"user:{g.current_user.id}")
    if blocked:
        return blocked
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key:
        return failure("IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key is required.", 400)
    try:
        body = HoldRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return failure("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)

    seat_ids = sorted(set(body.show_seat_ids))
    if len(seat_ids) != len(body.show_seat_ids):
        return failure("DUPLICATE_SEAT_IDS", "Each seat may appear only once.", 400)
    request_hash = sha256(f"{show_id}:{canonical_hash(body)}".encode()).hexdigest()

    now = datetime.now(timezone.utc)
    # A non-expired holder is sufficient to reject a single-seat request.
    # A free snapshot never authorizes a write: allocation still locks inventory.
    occupied = db.select(HoldItem.id).join(SeatHold).where(
        SeatHold.show_id == show_id, SeatHold.status == "ACTIVE",
        SeatHold.expires_at > now, HoldItem.show_seat_id == seat_ids[0],
    ).exists()
    row = db.session.execute(
        db.select(Show, IdempotencyRecord, occupied)
        .select_from(Show)
        .outerjoin(IdempotencyRecord, (
            (IdempotencyRecord.user_id == g.current_user.id)
            & (IdempotencyRecord.operation == "CREATE_HOLD")
            & (IdempotencyRecord.idempotency_key == key)
        ))
        .where(Show.id == show_id).with_for_update(read=True, of=Show)
    ).first()
    if not row:
        return failure("SHOW_NOT_FOUND", "Show not found.", 404)
    show, existing, held = row
    if existing:
        if existing.request_hash != request_hash:
            return failure("IDEMPOTENCY_KEY_REUSED", "The key was used with a different request.", 409)
        return jsonify(existing.response_json), existing.status_code

    if show.status != "SCHEDULED":
        return failure("SHOW_NOT_FOUND", "Show not found.", 404)
    if now < as_utc(show.booking_opens_at) or now > as_utc(show.booking_closes_at):
        return failure("BOOKING_CLOSED", "Booking is not currently open for this show.", 422)

    if len(seat_ids) == 1 and held:
        return failure("SEATS_UNAVAILABLE", "One or more selected seats are no longer available.",
                       409, {"unavailable_show_seat_ids": seat_ids})

    # Lock expired parents before inventory, including siblings outside the request.
    expired = db.session.scalars(db.select(SeatHold).where(
        SeatHold.status == "ACTIVE", SeatHold.expires_at <= now,
        SeatHold.id.in_(db.select(HoldItem.hold_id).where(HoldItem.show_seat_id.in_(seat_ids))),
    ).order_by(SeatHold.id).with_for_update()).all()
    siblings = {item.show_seat_id for old in expired for item in old.items}
    locked = db.session.scalars(db.select(ShowSeat).where(
        ShowSeat.show_id == show_id, ShowSeat.id.in_(siblings.union(seat_ids))
    ).order_by(ShowSeat.id).with_for_update()).all()
    seats = [seat for seat in locked if seat.id in seat_ids]
    if len(seats) != len(seat_ids):
        return failure("INVALID_SHOW_SEAT", "One or more seats do not belong to this show.", 400)
    for old in expired:
        old.status = "EXPIRED"
    released = []
    for seat in locked:
        if seat.id in siblings and seat.status == "HELD":
            seat.status = "AVAILABLE"
            seat.version += 1
            if seat.id not in seat_ids:
                released.append(seat.id)

    unavailable = [seat.id for seat in seats if seat.status != "AVAILABLE"]
    if unavailable:
        db.session.rollback()
        return failure("SEATS_UNAVAILABLE", "One or more selected seats are no longer available.", 409, {"unavailable_show_seat_ids": unavailable})

    if body.expected_total is not None and sum(s.price for s in seats) != body.expected_total:
        db.session.rollback()
        return failure("PRICE_CHANGED", "Prices changed. Review the updated total before reserving.", 409)

    expires_at = now + timedelta(seconds=current_app.config.get("HOLD_DURATION_SECONDS", 300))
    hold = SeatHold(user_id=g.current_user.id, show_id=show_id, expires_at=expires_at)
    for seat in seats:
        hold.items.append(HoldItem(show_seat=seat, price=seat.price))
        seat.status = "HELD"
        seat.version += 1
    db.session.add(hold)
    db.session.flush()
    response_body = hold_response(hold)
    db.session.add(IdempotencyRecord(user_id=g.current_user.id, operation="CREATE_HOLD", idempotency_key=key, request_hash=request_hash, response_json=response_body, status_code=201))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = db.session.scalar(db.select(IdempotencyRecord).where(IdempotencyRecord.user_id == g.current_user.id, IdempotencyRecord.operation == "CREATE_HOLD", IdempotencyRecord.idempotency_key == key))
        if existing and existing.request_hash == request_hash:
            return jsonify(existing.response_json), existing.status_code
        return failure("IDEMPOTENCY_KEY_REUSED", "The key was used with a different request.", 409)

    # Don't retry a failed Redis connection for each optional side effect.
    if g.get("redis_unavailable"):
        return jsonify(response_body), 201
    try:
        current_app.extensions["redis"].setex(f"hold:{hold.id}", int((expires_at - now).total_seconds()), str(g.current_user.id))
    except Exception:
        # Redis is a TTL hint. A failed hint must not undo a committed hold.
        current_app.logger.warning("Could not write Redis TTL hint for hold %s", hold.id)
    cache_delete(f"catalogue:show:{show_id}:seats")
    if released:
        publish_seat_status(show_id, released, "AVAILABLE", max(row.version for row in locked if row.id in released))
    publish_seat_status(show_id, seat_ids, "HELD", max(seat.version for seat in seats))
    return jsonify(response_body), 201


@holds_bp.get("/holds/<hold_id>")
def get_hold(hold_id: str):
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    hold = db.session.get(SeatHold, hold_id)
    if not hold or hold.user_id != g.current_user.id:
        return failure("HOLD_NOT_FOUND", "Hold not found.", 404)
    from app.models import Booking
    booking = db.session.scalar(db.select(Booking).where(Booking.hold_id == hold.id))
    body = hold_response(hold)
    if booking:
        body["quote"] = dict(coupon=booking.promotion.code if booking.promotion else "",
                             amount=str(booking.amount), discount=str(booking.discount), locked=True)
    return jsonify(body), 200


@holds_bp.delete("/holds/<hold_id>")
def release_hold(hold_id: str):
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    hold = db.session.scalar(db.select(SeatHold).where(SeatHold.id == hold_id).with_for_update())
    if not hold or hold.user_id != g.current_user.id:
        return failure("HOLD_NOT_FOUND", "Hold not found.", 404)
    if hold.status != "ACTIVE":
        return jsonify(hold_response(hold)), 200

    seat_ids = sorted(item.show_seat_id for item in hold.items)
    seats = db.session.scalars(db.select(ShowSeat).where(ShowSeat.id.in_(seat_ids)).order_by(ShowSeat.id).with_for_update()).all()
    for seat in seats:
        if seat.status == "HELD":
            seat.status = "AVAILABLE"
            seat.version += 1
    hold.status = "RELEASED"
    db.session.commit()
    try:
        current_app.extensions["redis"].delete(f"hold:{hold.id}")
    except Exception:
        current_app.logger.warning("Could not remove Redis TTL hint for hold %s", hold.id)
    cache_delete(f"catalogue:show:{hold.show_id}:seats")
    publish_seat_status(hold.show_id, seat_ids, "AVAILABLE", max((seat.version for seat in seats), default=0))
    return jsonify(hold_response(hold)), 200
