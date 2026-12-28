"""Reserve campaign capacity in the same transaction as checkout."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import and_, or_, select, func

from app.extensions import db
from app.models import Booking, SeatHold, Show, User
from app.models.bookings import Promotion


def uses(now):
    return (select(Booking).join(SeatHold, Booking.hold_id == SeatHold.id)
            .where(or_(Booking.status.in_(["CONFIRMED", "CANCELLED"]),
                       and_(Booking.status == "PENDING_PAYMENT", SeatHold.status == "ACTIVE",
                            SeatHold.expires_at > now))))


def price(hold, code, subtotal, reserve):
    # Ordinary checkouts also serialize against first-order reservations.
    if reserve:
        db.session.scalar(select(User.id).where(User.id == hold.user_id).with_for_update())
    if not code:
        return None, Decimal("0.00")
    show = db.session.get(Show, hold.show_id)
    query = select(Promotion).where(Promotion.venue_id == show.auditorium.venue_id,
                                    Promotion.code == code)
    promo = db.session.scalar(query.with_for_update() if reserve else query)
    now = datetime.now(timezone.utc)
    if not promo or not promo.active or promo.event_id not in (None, show.event_id):
        raise ValueError("This code is unavailable for this show.")
    expiry = promo.expires_at
    if (expiry if expiry.tzinfo else expiry.replace(tzinfo=timezone.utc)) <= now:
        raise ValueError("This code has expired.")
    if subtotal < promo.minimum:
        raise ValueError(f"Minimum order is INR {promo.minimum}.")
    used = uses(now)
    if promo.first_only and db.session.scalar(used.where(Booking.user_id == hold.user_id).limit(1)):
        raise ValueError("Only available on your first booking.")
    count = used.where(Booking.promotion_id == promo.id).with_only_columns(func.count(Booking.id))
    if db.session.scalar(count) >= promo.max_uses:
        raise ValueError("This code has reached its usage limit.")
    discount = promo.value if promo.kind == "FIXED" else (
        subtotal * promo.value / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if discount <= 0 or subtotal - discount < 1:
        raise ValueError("This offer must save at least one paise and leave INR 1 payable.")
    return promo, discount


def seat_prices(items, subtotal, discount):
    # Round cumulative shares so the final seat absorbs any fractional paise.
    previous = running = Decimal(0)
    for item in items:
        running += item.price
        share = (discount * running / subtotal).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if discount else 0
        yield item.price - (share - previous)
        previous = share
