"""Full refunds. Persist intent before I/O and reconcile using the original key."""
from datetime import datetime, timedelta, timezone
import re
from typing import NamedTuple

import requests
from celery import shared_task
from flask import current_app

from app.extensions import db
from app.models import Payment, OutboxEvent
from app.tasks import worker_app


class RefundJob(NamedTuple):
    payment_id: str
    provider: str
    charge: str | None
    order: str | None
    amount: int
    currency: str
    reference: str | None
    attempt: int


def provider_result(job: RefundJob):
    pid, provider, charge, order, amount, currency, reference, attempt = job
    cfg = current_app.config
    if provider == "SIMULATED" and cfg["APP_ENV"] in ("development", "testing"):
        return ("processed" if reference else "pending"), "sim-" + pid
    if (provider != "RAZORPAY" or cfg["PAYMENT_PROVIDER"] != provider or not cfg["RAZORPAY_REFUNDS_ENABLED"]
            or not cfg["RAZORPAY_KEY_ID"] or not cfg["RAZORPAY_KEY_SECRET"]
            or not re.fullmatch(r"pay_[A-Za-z0-9]+", charge or "") or not order
            or currency != "INR" or amount <= 0):
        return "review", reference

    def request(method, path, **kwargs):
        response = requests.request(method, "https://api.razorpay.com/v1/" + path,
            auth=(cfg["RAZORPAY_KEY_ID"], cfg["RAZORPAY_KEY_SECRET"]),
            timeout=(3, 8), allow_redirects=False, **kwargs)
        response.raise_for_status()
        if response.status_code != 200 or not isinstance(response.json(), dict):
            raise ValueError("Unexpected provider response")
        return response.json()

    if reference:
        result = request("GET", f"refunds/{reference}")
    else:
        source = request("GET", f"payments/{charge}")
        if (source.get("id") != charge or source.get("order_id") != order
                or source.get("amount") != amount or source.get("currency") != currency):
            return "review", None
        if source.get("status") == "authorized":
            return "retry", None
        if source.get("amount_refunded", 0) or source.get("status") == "refunded":
            # A previous POST may have completed after the client timed out.
            refunds = request("GET", f"payments/{charge}/refunds")
            matches = [r for r in refunds.get("items", []) if r.get("receipt") == pid]
            if len(matches) != 1:
                return "review", None
            result = matches[0]
        elif source.get("status") == "captured":
            result = request("POST", f"payments/{charge}/refund",
                headers={"X-Refund-Idempotency": pid},
                json={"amount": amount, "speed": "normal", "receipt": pid})
        else:
            return "review", None
    rid = result.get("id")
    if (not re.fullmatch(r"rfnd_[A-Za-z0-9]+", rid or "")
            or (reference and rid != reference) or result.get("payment_id") != charge
            or result.get("amount") != amount or result.get("currency") != currency
            or result.get("receipt") != pid):
        return "review", reference
    return result.get("status"), rid


def process_one():
    now = datetime.now(timezone.utc)
    with db.session.begin():
        payment = db.session.scalar(db.select(Payment).where(
            Payment.status.in_(["REFUND_REQUIRED", "REFUND_INITIATED", "REFUND_PROCESSING"]),
            Payment.refund_due_at <= now
        ).order_by(Payment.refund_due_at, Payment.id).limit(1).with_for_update(skip_locked=True))
        if not payment:
            return False
        if payment.provider == "RAZORPAY" and payment.gateway_mode:
            from app.bookings.provider import mode
            if payment.gateway_mode != mode():
                payment.status = "REFUND_REVIEW"
                payment.check_issue = "MODE_MISMATCH"
                payment.refund_due_at = None
                return True
        payment.refund_attempts += 1
        payment.refund_due_at = now + timedelta(minutes=2)
        payment.status = "REFUND_PROCESSING" if payment.provider_refund_id else "REFUND_INITIATED"
        job = RefundJob(payment.id, payment.provider, payment.provider_payment_id, payment.provider_order_id,
               int(payment.amount * 100), payment.currency, payment.provider_refund_id, payment.refund_attempts)

    # The lease expires after a crash. Never hold inventory or payment locks over HTTP.
    try:
        outcome, reference = provider_result(job)
    except requests.HTTPError as exc:
        code = exc.response.status_code
        outcome = "retry" if code in (408, 409, 429) or code >= 500 else "review"
        reference = job.reference
    except (requests.RequestException, ValueError):
        outcome, reference = "retry", job.reference

    with db.session.begin():
        payment = db.session.scalar(db.select(Payment).where(Payment.id == job.payment_id)
                                    .with_for_update().execution_options(populate_existing=True))
        if payment.refund_attempts != job.attempt or payment.status not in ("REFUND_INITIATED", "REFUND_PROCESSING"):
            return True
        payment.provider_refund_id = reference
        now = datetime.now(timezone.utc)
        if outcome == "pending" and payment.refund_attempts < 336:
            payment.status = "REFUND_PROCESSING"
            payment.refund_due_at = now + timedelta(seconds=5 if payment.provider == "SIMULATED" else 300)
            return True
        if outcome == "retry" and payment.refund_attempts < (336 if reference else 6):
            payment.refund_due_at = now + timedelta(seconds=min(300, 5 * 2 ** min(6, payment.refund_attempts)))
            return True
        payment.refund_due_at = None
        payment.status = {"processed": "REFUNDED", "failed": "REFUND_FAILED"}.get(outcome, "REFUND_REVIEW")
        if payment.status != "REFUNDED":
            payment.failure_reason = "Refund failed at provider" if outcome == "failed" else "Manual reconciliation required"
            current_app.logger.warning("Refund %s for payment %s", payment.status, payment.id)
        booking = payment.booking
        db.session.add(OutboxEvent(event_type=payment.status, aggregate_type="PAYMENT",
            aggregate_id=payment.id, payload={"booking_id": booking.id, "user_id": booking.user_id,
                "booking_reference": booking.booking_reference, "show_id": booking.show_id,
                "payment_id": payment.id, "amount": str(payment.amount), "currency": payment.currency,
                "simulated": payment.provider == "SIMULATED", "refund_reference": reference}))
    return True


@shared_task(name="payments.process_refunds")
def process_refunds(batch_size=20):
    with worker_app().app_context():
        for count in range(batch_size):
            if not process_one():
                return count
    return batch_size
