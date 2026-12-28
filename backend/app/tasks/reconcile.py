"""Recover missed provider events and retire unpaid expired checkouts."""
from datetime import datetime, timedelta, timezone
from celery import shared_task
from flask import current_app
from app.bookings.provider import reconcile
from app.extensions import db
from app.models import Booking, Payment, SeatHold
from app.tasks import worker_app


def close_expired():
    now = datetime.now(timezone.utc)
    with db.session.begin():
        rows = db.session.scalars(db.select(Booking).join(SeatHold, SeatHold.id == Booking.hold_id).where(
            Booking.status == "PENDING_PAYMENT",
            (SeatHold.expires_at <= now) | (SeatHold.status != "ACTIVE"),
            ~Booking.payments.any(Payment.status == "SUCCESS")
        ).limit(100).with_for_update(skip_locked=True, of=Booking)).all()
        for booking in rows:
            booking.status = "EXPIRED"
            for payment in booking.payments:
                if payment.provider == "SIMULATED" and payment.status == "INITIATED":
                    payment.status = "FAILED"
                    payment.failure_reason = "Hold expired before simulation"


def claim():
    now = datetime.now(timezone.utc)
    with db.session.begin():
        payment = db.session.scalar(db.select(Payment).where(
            Payment.provider == "RAZORPAY", Payment.status.in_(["INITIATED", "FAILED"]),
            Payment.check_due_at <= now
        ).order_by(Payment.check_due_at).limit(1).with_for_update(skip_locked=True))
        if payment:
            payment.check_due_at = now + timedelta(minutes=2)
            return payment.id


@shared_task(name="payments.reconcile")
def reconcile_orders():
    with worker_app().app_context():
        close_expired()
        if current_app.config["PAYMENT_PROVIDER"] != "RAZORPAY":
            return 0
        current_app.config["PAYMENTS_ASYNC"] = True
        for index in range(20):
            pid = claim()
            if not pid:
                return index
            try:
                reconcile(pid)
            finally:
                db.session.remove()
        return 20
