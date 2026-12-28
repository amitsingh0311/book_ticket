"""Run as python -m scripts.reconcile_inventory during a maintenance window."""
import argparse
from datetime import datetime, timezone

from app.common.cache import cache_delete
from app.extensions import db
from app.factory import create_app
from app.models import Booking, BookingItem, HoldItem, Payment, SeatHold, ShowSeat
from app.realtime import publish_seat_status


def reconcile(apply=False):
    now = datetime.now(timezone.utc)
    updates = []
    with db.session.begin():
        stale = db.session.scalars(db.select(Booking).join(SeatHold, Booking.hold_id == SeatHold.id)
            .where(Booking.status == "PENDING_PAYMENT",
                   (SeatHold.status != "ACTIVE") | (SeatHold.expires_at <= now))
            .order_by(Booking.id).with_for_update(of=Booking)).all()
        for booking in stale:
            paid = db.session.scalar(db.select(Payment.id).where(
                Payment.booking_id == booking.id, Payment.status == "SUCCESS"))
            print("review paid booking" if paid else "expire booking", booking.id)
            if apply and not paid:
                booking.status = "EXPIRED"
        expired = db.session.scalars(db.select(SeatHold).where(
            SeatHold.status == "ACTIVE", SeatHold.expires_at <= now
        ).order_by(SeatHold.id).with_for_update()).all()
        for hold in expired:
            print("expire hold", hold.id)
            if apply:
                hold.status = "EXPIRED"
        protected = db.select(HoldItem.show_seat_id).join(SeatHold).where(
            SeatHold.status == "ACTIVE", SeatHold.expires_at > now)
        sold = db.select(BookingItem.show_seat_id).join(Booking).where(Booking.status == "CONFIRMED")
        seats = db.session.scalars(db.select(ShowSeat).where(
            ShowSeat.status == "HELD", ShowSeat.id.not_in(protected), ShowSeat.id.not_in(sold)
        ).order_by(ShowSeat.id).with_for_update()).all()
        for seat in seats:
            print("release seat", seat.id)
            if apply:
                seat.status = "AVAILABLE"
                seat.version += 1
                updates.append((seat.show_id, seat.id, seat.version))
    for show_id, seat_id, version in updates:
        cache_delete(f"catalogue:show:{show_id}:seats")
        publish_seat_status(show_id, [seat_id], "AVAILABLE", version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with create_app().app_context():
        reconcile(args.apply)
