"""Pending booking, simulated payment, and atomic confirmation workflows."""

from datetime import datetime, timezone, timedelta
import re
import requests
from app.bookings.offers import price, seat_prices
from app.bookings.provider import mode, razorpay, reconcile
import hashlib
import hmac
import json
from uuid import uuid4

from flask import Blueprint, current_app, g, jsonify, request
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError

from app.bookings.transitions import apply_outcome, schedule_refund
from app.auth.routes import require_access_token
from app.common.cache import cache_delete
from app.extensions import db
from app.models import Show, Auditorium, Booking, BookingAuditLog, BookingItem, HoldItem, OutboxEvent, Payment, SeatHold, ShowSeat, WebhookEvent
from app.realtime import publish_seat_status

bookings_bp = Blueprint("bookings", __name__, url_prefix="/api/v1")


class CreateBookingRequest(BaseModel):
    coupon: str = Field(default="", max_length=24)
    hold_id: str = Field(min_length=36, max_length=36)


class CreatePaymentRequest(BaseModel):
    booking_id: str = Field(min_length=36, max_length=36)


def failure(code: str, message: str, status: int):
    return jsonify({"error": {"code": code, "message": message}}), status


def is_expired(value) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value <= datetime.now(timezone.utc)


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def booking_response(booking: Booking) -> dict:
    refunds = [
        {"payment_id": p.id, "status": "REFUND_REVIEW" if p.status == "REFUND_REQUIRED" and not p.refund_due_at else p.status,
         "amount": str(p.amount), "currency": p.currency, "reason": p.refund_reason,
         "simulated": p.provider == "SIMULATED", "reference": p.provider_refund_id, "updated_at": p.updated_at.isoformat()}
        for p in booking.payments if p.status.startswith("REFUND")
    ]
    show = booking.show
    room = show.auditorium
    now = datetime.now(timezone.utc)
    valid = (booking.status == "CONFIRMED" and show.status == "SCHEDULED"
             and as_utc(show.ends_at) > now and any(p.status == "SUCCESS" for p in booking.payments))
    details = dict(event_id=show.event_id, title=show.event.title, poster_url=show.event.poster_url, category=show.event.category,
                   venue=room.venue.name, city=room.venue.city, address=room.venue.address,
                   auditorium=room.name, timezone=room.venue.timezone,
                   starts_at=as_utc(show.starts_at).isoformat(), ends_at=as_utc(show.ends_at).isoformat())
    items = [dict(show_seat_id=i.show_seat_id, seat_label=i.seat_label, unit_price=str(i.unit_price),
                  is_active=i.is_active, admitted_at=as_utc(i.admitted_at).isoformat() if i.admitted_at else None,
                  ticket_code=i.ticket_code if valid and i.is_active and not i.admitted_at else None)
             for i in booking.items]
    cancellable = valid and as_utc(show.starts_at) > now and not any(i.admitted_at for i in booking.items)
    retry_until = None
    if booking.status == "PENDING_PAYMENT" and not any(
        p.status != "INITIATED" or p.check_issue for p in booking.payments
    ):
        held = db.session.get(SeatHold, booking.hold_id)
        if held and held.status == "ACTIVE" and as_utc(held.expires_at) > now:
            retry_until = as_utc(held.expires_at).isoformat()
    return {"coupon": booking.promotion.code if booking.promotion else "", "discount": str(booking.discount), "retry_until": retry_until, "resume_hold_id": booking.hold_id if retry_until else None, "show": details, "cancellable": cancellable, "refunds": refunds, "booking_id": booking.id, "booking_reference": booking.booking_reference, "show_id": booking.show_id, "status": booking.status, "amount": str(booking.amount), "currency": booking.currency, "items": items}


def replay(booking, code):
    if code != (booking.promotion.code if booking.promotion else ""):
        return failure("CHECKOUT_LOCKED", "Checkout already started. Refresh to resume the original total.", 409)
    return jsonify({**booking_response(booking), "locked": True}), 200


@bookings_bp.post("/bookings/quote")
@bookings_bp.post("/bookings")
def create_booking():
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    key = request.headers.get("Idempotency-Key", "").strip()
    preview = request.path.endswith("/quote")
    if not key and not preview:
        return failure("IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key is required.", 400)
    try:
        body = CreateBookingRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return failure("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)

    code = body.coupon.strip().upper()
    existing = None if preview else db.session.scalar(db.select(Booking).where(Booking.user_id == g.current_user.id, Booking.idempotency_key == key))
    if existing:
        if existing.hold_id != body.hold_id:
            return failure("IDEMPOTENCY_KEY_REUSED", "Different hold.", 409)
        return replay(existing, code)

    hold = db.session.scalar(db.select(SeatHold).where(SeatHold.id == body.hold_id).with_for_update())
    if not hold or hold.user_id != g.current_user.id:
        return failure("HOLD_NOT_FOUND", "Hold not found.", 404)
    if hold.status != "ACTIVE" or is_expired(hold.expires_at):
        return failure("HOLD_EXPIRED", "The hold is no longer active.", 422)

    previous = db.session.scalar(db.select(Booking).where(Booking.hold_id == hold.id))
    if previous:
        return replay(previous, code)
    items = sorted(hold.items, key=lambda item: item.show_seat_id)
    amount = sum((item.price for item in items), start=0)
    try:
        promo, discount = price(hold, code, amount, not preview)
    except ValueError as exc:
        return failure("INVALID_COUPON", str(exc), 422)
    if preview:
        return jsonify(coupon=code, discount=str(discount), amount=str(amount - discount), locked=False)
    booking = Booking(promotion=promo, discount=discount, booking_reference=f"BK-{uuid4().hex[:10].upper()}", user_id=g.current_user.id, show_id=hold.show_id, hold_id=hold.id, status="PENDING_PAYMENT", amount=amount - discount, currency="INR", idempotency_key=key)
    for item, net in zip(items, seat_prices(items, amount, discount)):
        seat = item.show_seat.seat
        booking.items.append(BookingItem(show_seat_id=item.show_seat_id, seat_label=f"{seat.row_label}{seat.seat_number}", unit_price=net))
    db.session.add(booking)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return failure("BOOKING_CONFLICT", "Booking already exists. Refresh bookings.", 409)
    return jsonify(booking_response(booking)), 201


@bookings_bp.post("/payments")
def create_payment():
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key:
        return failure("IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key is required.", 400)
    try:
        body = CreatePaymentRequest.model_validate(request.get_json(silent=True) or {})
    except ValidationError as exc:
        return failure("VALIDATION_ERROR", exc.errors()[0]["msg"], 400)

    booking = db.session.scalar(db.select(Booking).where(Booking.id == body.booking_id).with_for_update())
    if not booking or booking.user_id != g.current_user.id:
        return failure("BOOKING_NOT_FOUND", "Booking not found.", 404)
    # Namespace keys without rewriting existing rows. Legacy retries remain scoped to this booking.
    scoped_key = hashlib.sha256(f"{g.current_user.id}:{key}".encode()).hexdigest()
    payment = db.session.scalar(db.select(Payment).where(Payment.idempotency_key == scoped_key))
    if not payment:
        payment = db.session.scalar(db.select(Payment).where(
            Payment.idempotency_key == key, Payment.booking_id == booking.id
        ))
    if payment and payment.booking_id != booking.id:
        return failure("IDEMPOTENCY_KEY_REUSED", "Different payment request.", 409)
    if not payment:
        payment = db.session.scalar(db.select(Payment).where(
            Payment.booking_id == booking.id, Payment.status.in_(["INITIATED", "SUCCESS"])
        ))
    if payment and payment.status != "INITIATED":
        return payment_response(payment), 200
    if payment and payment.provider != current_app.config["PAYMENT_PROVIDER"]:
        return failure("PROVIDER_MISMATCH", "Payment provider changed.", 409)
    hold = db.session.scalar(db.select(SeatHold).where(SeatHold.id == booking.hold_id).with_for_update())
    if hold.status != "ACTIVE" or is_expired(hold.expires_at):
        return failure("HOLD_EXPIRED", "Hold expired.", 422)
    if booking.status != "PENDING_PAYMENT":
        return failure("BOOKING_NOT_PAYABLE", "Booking is not awaiting payment.", 422)
    if payment:
        if payment.provider == "RAZORPAY":
            pid = payment.id
            state = reconcile(pid)
            if state in ("CAPTURED", "SETTLED", "PROCESSING"):
                return jsonify({"payment_id": pid, "status": "PROCESSING"}), 202
            if state not in ("UNPAID", "RETRYABLE"):
                return failure("PAYMENT_REVIEW", "Cannot verify this order. Check My bookings before retrying.", 409)
            payment = db.session.get(Payment, pid)
            if payment.status != "INITIATED" or is_expired(hold.expires_at) or hold.status != "ACTIVE":
                return failure("PAYMENT_CHANGED", "Check the latest booking status.", 409)
        return payment_response(payment), 200
    if current_app.config["PAYMENT_PROVIDER"] == "SIMULATED" and current_app.config["APP_ENV"] not in {"development", "testing"}:
        return failure("PROVIDER_DISABLED", "Simulation is disabled.", 403)
    payment = Payment(booking_id=booking.id, amount=booking.amount, currency=booking.currency, status="INITIATED", idempotency_key=scoped_key, provider=current_app.config["PAYMENT_PROVIDER"])
    if payment.provider == "RAZORPAY":
        if not current_app.config["RAZORPAY_KEY_ID"] or not current_app.config["RAZORPAY_KEY_SECRET"]:
            return failure("PAYMENT_PROVIDER_NOT_CONFIGURED", "Razorpay credentials are not configured.", 503)
        try:
            amount = int(booking.amount * 100)
            order = razorpay("POST", "orders", json={"amount": amount, "currency": booking.currency,
                                                       "receipt": booking.booking_reference})
            if (not isinstance(order.get("id"), str) or not re.fullmatch(r"order_[A-Za-z0-9]+", order["id"])
                    or order.get("amount") != amount or order.get("currency") != booking.currency
                    or order.get("receipt") != booking.booking_reference):
                raise ValueError("Order mismatch")
            payment.provider_order_id = order["id"]
            payment.gateway_mode = mode()
            payment.check_due_at = datetime.now(timezone.utc) + timedelta(seconds=45)
        except (requests.RequestException, ValueError):
            db.session.rollback()
            return failure("PAYMENT_PROVIDER_UNAVAILABLE", "Razorpay could not create an order.", 503)
    db.session.add(payment)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return failure("PAYMENT_CONFLICT", "Payment already exists.", 409)
    return payment_response(payment), 201


def payment_response(payment):
    return jsonify({"payment_id": payment.id, "booking_id": payment.booking_id, "status": payment.status, "amount": str(payment.amount), "currency": payment.currency, "provider": payment.provider, "provider_order_id": payment.provider_order_id, "razorpay_key_id": current_app.config["RAZORPAY_KEY_ID"] if payment.provider == "RAZORPAY" else None})


@bookings_bp.post("/payments/<payment_id>/simulate")
def simulate_payment(payment_id: str):
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    payment = db.session.get(Payment, payment_id)
    if not payment or payment.booking.user_id != g.current_user.id:
        return failure("PAYMENT_NOT_FOUND", "Payment not found.", 404)
    outcome = (request.get_json(silent=True) or {}).get("outcome", "success").upper()
    if outcome not in {"SUCCESS", "FAILED"}:
        return failure("INVALID_PAYMENT_OUTCOME", "Outcome must be SUCCESS or FAILED.", 400)
    return process_payment_event(payment_id, outcome, f"sim-{uuid4()}")


@bookings_bp.post("/payments/<payment_id>/verify")
def verify_payment(payment_id: str):
    """Verify the Checkout response before applying the existing confirmation flow."""
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    payment = db.session.get(Payment, payment_id)
    if not payment or payment.booking.user_id != g.current_user.id or payment.provider != "RAZORPAY":
        return failure("PAYMENT_NOT_FOUND", "Payment not found.", 404)
    body = request.get_json(silent=True) or {}
    order_id = str(body.get("razorpay_order_id", ""))
    payment_id_from_provider = str(body.get("razorpay_payment_id", ""))
    signature = str(body.get("razorpay_signature", ""))
    if order_id != payment.provider_order_id or not payment_id_from_provider or not signature:
        return failure("INVALID_PAYMENT_RESPONSE", "The Razorpay payment response is incomplete or mismatched.", 400)
    if not current_app.config["RAZORPAY_KEY_SECRET"]:
        return failure("PAYMENT_PROVIDER_NOT_CONFIGURED", "Missing signing secret.", 503)
    expected = hmac.new(current_app.config["RAZORPAY_KEY_SECRET"].encode(), f"{payment.provider_order_id}|{payment_id_from_provider}".encode(), hashlib.sha256).hexdigest()
    if not signature.isascii() or not hmac.compare_digest(expected, signature):
        return failure("INVALID_PAYMENT_SIGNATURE", "Razorpay signature verification failed.", 400)
    state = reconcile(payment_id, payment_id_from_provider)
    if state in ("CAPTURED", "SETTLED"):
        return payment_response(db.session.get(Payment, payment_id)), 200
    if state in ("PROCESSING", "UNPAID", "LOOKUP_FAILED"):
        return jsonify({"payment_id": payment_id, "status": "PROCESSING"}), 202
    return failure("CAPTURE_UNVERIFIED", "Payment could not be verified. Check My bookings.", 409)


@bookings_bp.post("/webhooks/payments")
def payment_webhook():
    payload = request.get_json(silent=True) or {}
    payment_id = payload.get("payment_id")
    event_id = request.headers.get("Provider-Event-Id") or payload.get("provider_event_id")
    outcome = str(payload.get("outcome", "")).upper()
    if not payment_id or not event_id or outcome not in {"SUCCESS", "FAILED"}:
        return failure("INVALID_PAYMENT_WEBHOOK", "payment_id, provider event ID, and valid outcome are required.", 400)
    return process_payment_event(payment_id, outcome, event_id)


@bookings_bp.post("/webhooks/razorpay")
def razorpay_webhook():
    """Verify and process Razorpay's server-to-server webhook."""
    raw_body = request.get_data()
    signature = request.headers.get("X-Razorpay-Signature", "")
    secret = current_app.config["RAZORPAY_WEBHOOK_SECRET"]
    if not secret or not signature:
        return failure("INVALID_RAZORPAY_WEBHOOK", "Webhook signature is required.", 400)
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not signature.isascii() or not hmac.compare_digest(expected, signature):
        return failure("INVALID_RAZORPAY_WEBHOOK", "Webhook signature verification failed.", 400)
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return failure("INVALID_RAZORPAY_WEBHOOK", "Webhook body must be valid JSON.", 400)
    if not isinstance(payload, dict) or not isinstance(payload.get("payload"), dict):
        return failure("INVALID_RAZORPAY_WEBHOOK", "Invalid event payload.", 400)
    event_type = payload.get("event", "")
    if event_type in {"refund.created", "refund.processed", "refund.failed"}:
        # Signed events can wake reconciliation. Only the provider lookup
        # establishes settlement, never the webhook snapshot alone.
        refund = payload.get("payload", {}).get("refund", {}).get("entity", {})
        reference, charge = refund.get("id"), refund.get("payment_id")
        if not reference or not charge:
            return failure("INVALID_REFUND", "Missing provider refund or payment ID.", 400)
        payment = db.session.scalar(db.select(Payment).where(
            Payment.provider == "RAZORPAY", Payment.provider_payment_id == charge,
            Payment.provider_refund_id == reference,
            Payment.status == "REFUND_PROCESSING",
        ).with_for_update())
        if payment:
            payment.refund_due_at = datetime.now(timezone.utc)
            db.session.commit()
        return jsonify({"received": True}), 200
    entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    provider_order_id = entity.get("order_id")
    if not provider_order_id:
        return failure("INVALID_ORDER", "Missing provider order.", 400)
    payment = db.session.scalar(db.select(Payment).where(Payment.provider_order_id == provider_order_id))
    if not payment:
        return failure("PAYMENT_NOT_FOUND", "Razorpay order is not known to this application.", 404)
    if event_type not in {"payment.captured", "order.paid", "payment.failed", "payment.authorized"}:
        return jsonify({"ignored": True}), 200
    # A failed attempt does not close an order. A later attempt may succeed.
    state = reconcile(payment.id)
    if state == "LOOKUP_FAILED":
        return failure("LOOKUP_FAILED", "Provider lookup unavailable.", 503)
    return jsonify({"received": True, "state": state}), 200


def process_payment_event(payment_id: str, outcome: str, provider_event_id: str, provider: str = "SIMULATED", payload: dict | None = None, charge_id: str | None = None):
    if provider != current_app.config["PAYMENT_PROVIDER"] or (
        provider == "SIMULATED" and current_app.config["APP_ENV"] not in {"development", "testing"}
    ):
        return failure("PROVIDER_DISABLED", "Payment provider disabled.", 403)
    booking_id = db.session.scalar(db.select(Payment.booking_id).where(Payment.id == payment_id))
    if not booking_id:
        return failure("PAYMENT_NOT_FOUND", "Payment not found.", 404)
    booking = db.session.scalar(db.select(Booking).where(Booking.id == booking_id).with_for_update().execution_options(populate_existing=True))
    existing_event = db.session.scalar(db.select(WebhookEvent).where(WebhookEvent.provider_event_id == provider_event_id))
    if existing_event and provider == "RAZORPAY" and existing_event.payload.get("payment_id") != payment_id:
        return failure("CHARGE_CONFLICT", "Payment reference conflict.", 409)
    if existing_event:
        payment = db.session.get(Payment, payment_id)
        return jsonify({"payment_id": payment_id, "status": payment.status if payment else "UNKNOWN", "duplicate": True}), 200

    payment = db.session.scalar(db.select(Payment).where(Payment.id == payment_id).with_for_update().execution_options(populate_existing=True))
    if not payment:
        return failure("PAYMENT_NOT_FOUND", "Payment not found.", 404)
    if payment.provider != provider:
        return failure("PROVIDER_MISMATCH", "Payment provider mismatch.", 409)
    if charge_id and payment.provider_payment_id and payment.status == "SUCCESS" and payment.provider_payment_id != charge_id:
        return failure("CHARGE_CONFLICT", "Payment reference conflict.", 409)
    if payment.status.startswith("REFUND") or payment.status in {"SUCCESS", outcome}:
        return jsonify({"payment_id": payment.id, "status": payment.status, "duplicate": True}), 200
    if charge_id:
        if db.session.scalar(db.select(Payment.id).where(Payment.provider_payment_id == charge_id, Payment.id != payment.id)):
            return failure("CHARGE_CONFLICT", "Payment reference conflict.", 409)
        payment.check_due_at = payment.check_issue = payment.failure_reason = None
        payment.checked_at = datetime.now(timezone.utc)
        payment.provider_payment_id = charge_id
    event = WebhookEvent(provider_event_id=provider_event_id, provider=provider, event_type=f"PAYMENT_{outcome}", payload=payload or {"payment_id": payment_id, "outcome": outcome}, status="PROCESSING")
    db.session.add(event)

    if current_app.config.get("PAYMENTS_ASYNC", False):
        payment.status = "SUCCESS" if outcome == "SUCCESS" else "FAILED"
        if outcome == "FAILED":
            payment.failure_reason = "Payment provider reported failure"
        event.status = "PROCESSED"
        event.processed_at = datetime.now(timezone.utc)
        db.session.add(OutboxEvent(
            event_type=f"PAYMENT_{'SUCCEEDED' if outcome == 'SUCCESS' else 'FAILED'}",
            aggregate_type="PAYMENT",
            aggregate_id=payment.id,
            payload={"payment_id": payment.id, "booking_id": payment.booking_id, "outcome": outcome},
        ))
        db.session.commit()
        return jsonify({"payment_id": payment.id, "booking_id": payment.booking_id, "status": payment.status, "booking_status": "PROCESSING"}), 202

    state, show_id, seat_ids, version = apply_outcome(booking, {
        "outcome": outcome, "payment_id": payment.id,
    })
    if state in {"EXPIRED", "REFUND_REQUIRED"}:
        schedule_refund(payment, "DUPLICATE_CHARGE" if state == "REFUND_REQUIRED" else "HOLD_EXPIRED_OR_INVENTORY_CHANGED")
    else:
        payment.status = outcome
    if provider == "SIMULATED" and outcome == "SUCCESS":
        payment.provider_payment_id = f"sim-payment-{uuid4().hex}"
    event.status = "PROCESSED"
    event.processed_at = datetime.now(timezone.utc)
    db.session.commit()
    if state == "CONFIRMED":
        cache_delete(f"catalogue:show:{show_id}:seats")
        publish_seat_status(show_id, seat_ids, "BOOKED", version)
    return jsonify({"payment_id": payment.id, "booking_id": booking.id, "status": payment.status}), 200


@bookings_bp.get("/bookings")
def list_bookings():
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    bookings = db.session.scalars(db.select(Booking).options(
        selectinload(Booking.payments), selectinload(Booking.items),
        selectinload(Booking.show).selectinload(Show.event),
        selectinload(Booking.show).selectinload(Show.auditorium).selectinload(Auditorium.venue)).where(Booking.user_id == g.current_user.id).order_by(Booking.created_at.desc())).all()
    return jsonify({"items": [booking_response(booking) for booking in bookings]}), 200


@bookings_bp.get("/bookings/<booking_id>")
def get_booking(booking_id: str):
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    booking = db.session.get(Booking, booking_id)
    if not booking or booking.user_id != g.current_user.id:
        return failure("BOOKING_NOT_FOUND", "Booking not found.", 404)
    return jsonify(booking_response(booking)), 200


@bookings_bp.post("/bookings/<booking_id>/cancel")
def cancel_booking(booking_id: str):
    auth_failure = require_access_token()
    if auth_failure:
        return auth_failure
    booking = db.session.scalar(db.select(Booking).where(Booking.id == booking_id).with_for_update())
    if not booking or booking.user_id != g.current_user.id:
        return failure("BOOKING_NOT_FOUND", "Booking not found.", 404)
    if booking.status != "CONFIRMED":
        return failure("BOOKING_NOT_CANCELLABLE", "Only confirmed bookings can be cancelled.", 422)
    if any(item.admitted_at for item in booking.items):
        return failure("ALREADY_ADMITTED", "A ticket on this booking has already been used.", 409)
    if as_utc(booking.show.starts_at) <= datetime.now(timezone.utc):
        return failure("CANCELLATION_CLOSED", "This show can no longer be cancelled.", 422)

    seat_ids = sorted(item.show_seat_id for item in booking.items if item.is_active)
    seats = db.session.scalars(db.select(ShowSeat).where(ShowSeat.id.in_(seat_ids)).order_by(ShowSeat.id).with_for_update()).all()
    for item in booking.items:
        item.is_active = False
    for seat in seats:
        seat.status = "AVAILABLE"
        seat.version += 1
    for payment in db.session.scalars(db.select(Payment).where(
        Payment.booking_id == booking.id, Payment.status == "SUCCESS"
    ).order_by(Payment.id).with_for_update()):
        db.session.add(OutboxEvent(event_type="PAYMENT_REFUND_REQUIRED", aggregate_type="PAYMENT",
            aggregate_id=payment.id, payload={"payment_id": payment.id, "booking_id": booking.id, "reason": "CANCELLED"}))
        schedule_refund(payment, "CANCELLED")
    booking.status = "CANCELLED"
    db.session.add(BookingAuditLog(booking_id=booking.id, action="CANCELLED", previous_status="CONFIRMED", new_status="CANCELLED", metadata_json={}))
    db.session.add(OutboxEvent(event_type="BOOKING_CANCELLED", aggregate_type="BOOKING", aggregate_id=booking.id, payload={"booking_id": booking.id, "user_id": booking.user_id, "booking_reference": booking.booking_reference, "show_id": booking.show_id, "amount": str(booking.amount), "currency": booking.currency}))
    db.session.commit()
    cache_delete(f"catalogue:show:{booking.show_id}:seats")
    publish_seat_status(booking.show_id, seat_ids, "AVAILABLE", max((seat.version for seat in seats), default=0))
    return jsonify(booking_response(booking)), 200
