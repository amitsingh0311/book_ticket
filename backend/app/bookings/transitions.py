"""Shared booking effects. Caller holds the booking lock and owns the transaction."""
import secrets
from datetime import datetime, timezone

from app.extensions import db
from app.models import BookingAuditLog, OutboxEvent, SeatHold, ShowSeat


def is_expired(value, now: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value <= now


def apply_outcome(booking, payload):
    status_update, show_id, seat_ids, version = None, None, [], 0
    outcome = payload["outcome"]
    if outcome == "FAILED":
        if booking.status == "PENDING_PAYMENT":
            booking.status = "PAYMENT_FAILED"
            status_update = "PAYMENT_FAILED"
    elif outcome == "SUCCESS":
        if booking.status == "CONFIRMED":
            audit = db.session.scalar(db.select(BookingAuditLog).where(
                BookingAuditLog.booking_id == booking.id, BookingAuditLog.action == "CONFIRMED"
            ))
            if audit and audit.metadata_json.get("payment_id") != payload["payment_id"]:
                db.session.add(OutboxEvent(
                    event_type="PAYMENT_REFUND_REQUIRED", aggregate_type="PAYMENT",
                    aggregate_id=payload["payment_id"], payload={"booking_id": booking.id,
                    "payment_id": payload["payment_id"], "reason": "DUPLICATE_CHARGE"},
                ))
                return "REFUND_REQUIRED", None, [], 0
            return None, None, [], 0
        hold = db.session.scalar(
            db.select(SeatHold).where(SeatHold.id == booking.hold_id).with_for_update()
        )
        seat_ids = sorted(item.show_seat_id for item in booking.items)
        seats = db.session.scalars(
            db.select(ShowSeat)
            .where(ShowSeat.id.in_(seat_ids))
            .order_by(ShowSeat.id)
            .with_for_update()
        ).all()
        now = datetime.now(timezone.utc)
        valid = (
            booking.status == "PENDING_PAYMENT"
            and hold is not None
            and hold.status == "ACTIVE"
            and not is_expired(hold.expires_at, now)
            and len(seats) == len(seat_ids)
            and all(seat.status == "HELD" for seat in seats)
        )
        if not valid:
            if booking.status == "PENDING_PAYMENT":
                booking.status = "EXPIRED"
            db.session.add(OutboxEvent(
                event_type="PAYMENT_REFUND_REQUIRED",
                aggregate_type="PAYMENT",
                aggregate_id=payload["payment_id"],
                payload={"payment_id": payload["payment_id"], "booking_id": booking.id, "reason": "HOLD_EXPIRED_OR_INVENTORY_CHANGED"},
            ))
            status_update = "EXPIRED"
        else:
            booking.status = "CONFIRMED"
            hold.status = "CONFIRMED"
            for item in booking.items:
                item.ticket_code = secrets.token_hex(16)
            for seat in seats:
                seat.status = "BOOKED"
                seat.version += 1
            version = max((seat.version for seat in seats), default=0)
            show_id = booking.show_id
            db.session.add(BookingAuditLog(
                booking_id=booking.id,
                action="CONFIRMED",
                previous_status="PENDING_PAYMENT",
                new_status="CONFIRMED",
                metadata_json={"payment_id": payload["payment_id"]},
            ))
            db.session.add(OutboxEvent(
                event_type="BOOKING_CONFIRMED",
                aggregate_type="BOOKING",
                aggregate_id=booking.id,
                payload={"booking_id": booking.id, "user_id": booking.user_id, "booking_reference": booking.booking_reference, "show_id": booking.show_id, "amount": str(booking.amount), "currency": booking.currency},
            ))
            status_update = "CONFIRMED"
    else:
        raise ValueError(f"Unsupported payment outcome: {outcome}")

    return status_update, show_id, seat_ids, version


def schedule_refund(payment, reason):
    if payment.status.startswith("REFUND"):
        return
    payment.status = "REFUND_REQUIRED"
    payment.refund_reason = reason
    payment.refund_due_at = datetime.now(timezone.utc)
    payment.failure_reason = None
