"""Provider reads are outside transactions. Only an unambiguous capture can settle."""
from datetime import datetime, timedelta, timezone
import re

import requests
from flask import current_app
from app.extensions import db
from app.models import Payment


def mode():
    return "TEST" if current_app.config["RAZORPAY_KEY_ID"].startswith("rzp_test_") else "LIVE"


def razorpay(method, path, **kwargs):
    cfg = current_app.config
    response = requests.request(method, "https://api.razorpay.com/v1/" + path,
        auth=(cfg["RAZORPAY_KEY_ID"], cfg["RAZORPAY_KEY_SECRET"]),
        allow_redirects=False, timeout=(2, 5), **kwargs)
    if response.status_code != 200 or not isinstance(response.json(), dict):
        raise ValueError("Unexpected Razorpay response")
    return response.json()


def check_attempts(order, amount, currency):
    if not re.fullmatch(r"order_[a-zA-Z0-9]+", order or ""):
        return "INVALID_ORDER", None
    result = razorpay("GET", f"orders/{order}/payments")
    items = result.get("items")
    if not isinstance(items, list) or result.get("count") != len(items):
        raise ValueError("Incomplete payment list")
    captured = []
    pending = False
    for item in items:
        if (not isinstance(item, dict) or item.get("order_id") != order
                or not isinstance(item.get("id"), str) or not re.fullmatch(r"pay_[A-Za-z0-9]+", item["id"])
                or item.get("amount") != amount or item.get("currency") != currency):
            return "PAYMENT_MISMATCH", None
        if item.get("amount_refunded", 0) or item.get("status") == "refunded":
            return "EXTERNAL_REFUND", None
        if item.get("status") == "captured" and item.get("captured") is True:
            captured.append(item["id"])
        elif item.get("status") in ("authorized", "created"):
            pending = True
        elif item.get("status") != "failed":
            return "UNKNOWN_STATE", None
    if len(captured) > 1:
        return "MULTIPLE_CAPTURES", None
    if captured:
        return "CAPTURED", captured[0]
    return ("PROCESSING" if pending else "RETRYABLE" if items else "UNPAID"), None


def reconcile(payment_id, expected=None):
    from app.bookings.routes import process_payment_event
    payment = db.session.get(Payment, payment_id)
    if not payment or payment.provider != "RAZORPAY" or current_app.config["PAYMENT_PROVIDER"] != "RAZORPAY":
        return "DISABLED"
    if payment.status.startswith("REFUND"):
        return "REFUND"
    order, amount, currency = payment.provider_order_id, int(payment.amount * 100), payment.currency
    wrong_mode = payment.gateway_mode and payment.gateway_mode != mode()
    db.session.rollback()
    try:
        state, charge = ("MODE_MISMATCH", None) if wrong_mode else check_attempts(order, amount, currency)
    except (requests.RequestException, ValueError):
        state, charge = "LOOKUP_FAILED", None
    if state == "CAPTURED" and expected and charge != expected:
        state = "CHARGE_MISMATCH"
    if state == "CAPTURED":
        _, status = process_payment_event(payment_id, "SUCCESS", "razorpay-capture-" + charge,
                                        provider="RAZORPAY", charge_id=charge)
        if status in (200, 202):
            return state
        state = "CHARGE_CONFLICT"
    row = db.session.scalar(db.select(Payment).where(Payment.id == payment_id)
                            .with_for_update().execution_options(populate_existing=True))
    if row.status not in ("INITIATED", "FAILED") and state not in ("CHARGE_CONFLICT", "MULTIPLE_CAPTURES", "PAYMENT_MISMATCH", "EXTERNAL_REFUND"):
        db.session.rollback()
        return "SETTLED"
    now = datetime.now(timezone.utc)
    age = now - row.created_at.replace(tzinfo=timezone.utc)
    row.checked_at = now
    row.check_issue = None if state in ("UNPAID", "RETRYABLE", "PROCESSING") else state
    if state == "RETRYABLE":
        row.failure_reason = "Attempt failed. Retry the same order before the hold expires."
    if row.status not in ("INITIATED", "FAILED"):
        row.check_due_at = None
    elif age >= timedelta(hours=72):
        row.check_due_at = None
        if state in ("UNPAID", "RETRYABLE"):
            row.status = "FAILED"
        elif state == "PROCESSING":
            row.check_issue = "CAPTURE_UNRESOLVED"
    else:
        delay = 45 if age < timedelta(minutes=10) else 600 if age < timedelta(hours=2) else 3600
        row.check_due_at = now + timedelta(seconds=delay)
    if row.check_issue:
        current_app.logger.warning("Payment reconciliation alert %s for %s", row.check_issue, row.id)
    db.session.commit()
    return state
