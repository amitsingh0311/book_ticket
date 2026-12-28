"""Venue-scoped paid ticket cohorts and physical screen inventory."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from flask import request
from sqlalchemy import case, func, or_, select

from app.admin import check, restrict
from app.extensions import db
from app.models import (Auditorium, Booking, BookingAuditLog, BookingItem, Event,
                        Payment, Seat, Show, ShowSeat, Venue)

IST = ZoneInfo("Asia/Kolkata")
DAY = timedelta(days=1)
ZERO = Decimal("0.00")


def local(dt):
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(IST)


def percent(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else 0


def boundaries():
    today = datetime.now(IST).date()
    end = date.fromisoformat(request.args.get("to", today.isoformat()))
    start = date.fromisoformat(request.args.get("from", (end - 29 * DAY).isoformat()))
    check(date(2000, 1, 1) <= start <= end <= date(2100, 12, 31) and (end - start).days < 366,
          "Choose a period between 1 and 366 days")
    def midnight(d):
        return datetime.combine(d, time.min, IST).astimezone(timezone.utc)
    return midnight(start), midnight(end + DAY)


def bucket(day, grain):
    if grain == "week":
        day -= day.weekday() * DAY
    if grain == "month":
        day = day.replace(day=1)
    return day.isoformat()


def sale_rows():
    # The confirmation audit identifies the sale even after full cancellation.
    # Refunds for duplicate charges and late captures did not sell tickets.
    mode = case((Payment.provider == "SIMULATED", "SIMULATED"),
                else_=func.coalesce(Payment.gateway_mode, "LEGACY"))
    query = (select(Booking.promotion_id.label("promo"), Booking.discount.label("saving"), Booking.id.label("bid"), Booking.user_id.label("buyer"),
                    Booking.status.label("status"), Booking.show_id.label("show"),
                    Payment.created_at.label("paid"), Payment.amount.label("gross"),
                    Payment.status.label("payment"), mode.label("mode"),
                    Venue.id.label("vid"), Venue.name.label("venue"),
                    Event.id.label("eid"), Event.title.label("event"))
             .select_from(Booking).join(Show, Booking.show_id == Show.id)
             .join(Auditorium).join(Venue).join(Event, Show.event_id == Event.id)
             .join(BookingAuditLog, BookingAuditLog.booking_id == Booking.id)
             .join(Payment, (Payment.booking_id == Booking.id) &
                   (Payment.id == BookingAuditLog.metadata_json["payment_id"].as_string()))
             .where(BookingAuditLog.action == "CONFIRMED",
                    Booking.status.in_(["CONFIRMED", "CANCELLED"]),
                    or_(Payment.status == "SUCCESS", Payment.status.like("REFUND%"))))
    return restrict(query, Venue.id).subquery()


def balance():
    return dict(gross=ZERO, refunded=ZERO, net=ZERO, orders=0)


def add(row, amount, refunded):
    row["gross"] += amount
    row["refunded"] += amount if refunded else ZERO
    row["net"] = row["gross"] - row["refunded"]
    row["orders"] += 1


def summary(rows, previous):
    result = balance()
    users = Counter()
    cancelled = refunded = 0
    for row in rows:
        add(result, row.gross, row.payment == "REFUNDED")
        users[row.buyer] += 1
        cancelled += row.status == "CANCELLED"
        refunded += row.payment == "REFUNDED"
    returning = len(users.keys() & previous)
    repeat = sum(n > 1 or uid in previous for uid, n in users.items())
    count = result["orders"]
    return dict(result, customers=len(users), new=len(users)-returning, returning=returning,
                repeat_rate=percent(repeat, len(users)), cancelled=cancelled,
                cancellation_rate=percent(cancelled, count), refund_rate=percent(refunded, count),
                average=(result["gross"] / max(1, count)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def inventory(start, stop, sales, mode):
    screens = {}
    for room in db.session.execute(restrict(
            select(Auditorium.id, Auditorium.name, Venue.name.label("venue")).join(Venue),
            Auditorium.venue_id)):
        screens[room.id] = dict(id=room.id, name=room.name, venue=room.venue,
                                hours=0, sold=0, capacity=0, shows=0)
    query = restrict(select(Show).join(Auditorium).where(
        Show.status == "SCHEDULED", Show.starts_at < stop, Show.ends_at > start), Auditorium.venue_id)
    shows = {}
    for show in db.session.scalars(query.options(db.joinedload(Show.event))):
        screen = screens[show.auditorium_id]
        begins, ends = local(show.starts_at), local(show.ends_at)
        screen["hours"] += (min(stop, ends) - max(start, begins)).total_seconds() / 3600
        if begins >= start:
            screen["shows"] += 1
            shows[show.id] = dict(id=show.id, title=show.event.title, screen_id=screen["id"],
                                  venue=screen["venue"], screen=screen["name"], starts=begins.isoformat(),
                                  capacity=0, sold=0, net=ZERO, cost=show.reported_cost)
    show_ids = query.where(Show.starts_at >= start).with_only_columns(Show.id)
    heat = {}
    seats = (select(ShowSeat.show_id, Seat.id, Seat.row_label, Seat.seat_number, ShowSeat.status)
             .join(Seat, Seat.id == ShowSeat.seat_id).where(
                 ShowSeat.show_id.in_(show_ids), ShowSeat.status != "BLOCKED"))
    for s in db.session.execute(seats.execution_options(yield_per=1000)):
        if s.show_id not in shows:
            continue
        show = shows[s.show_id]
        cell = heat.setdefault(s.id, dict(screen_id=show["screen_id"], row=s.row_label, number=s.seat_number,
                                          sold=0, capacity=0))
        for target in (cell, show, screens[show["screen_id"]]):
            target["capacity"] += 1
            target["sold"] += s.status == "BOOKED"
    totals = select(sales.c.show, func.sum(sales.c.gross)).where(
        sales.c.mode == mode, sales.c.show.in_(show_ids),
        sales.c.payment != "REFUNDED").group_by(sales.c.show)
    for sid, total in db.session.execute(totals):
        if sid in shows:
            shows[sid]["net"] = total
    for show in shows.values():
        show["profit"] = show["net"] - show["cost"] if show["cost"] is not None else None
        show["unsold"] = show["capacity"] - show["sold"]
        show["occupancy"] = percent(show["sold"], show["capacity"])
    for screen in screens.values():
        screen["utilization"] = percent(screen["hours"], (stop-start).days * 24)
        screen["hours"] = round(screen["hours"], 2)
        screen["unsold"] = screen["capacity"] - screen["sold"]
    return dict(shows=sorted(shows.values(), key=lambda x: x["starts"]),
                screens=list(screens.values()), heat=[heat[k] for k in sorted(heat)])


def report():
    start, stop = boundaries()
    last = start - (stop - start)
    grain = request.args.get("grain", "day")
    check(grain in ("day", "week", "month"), "Invalid time grouping")
    mode = request.args.get("mode", "LIVE")
    check(mode in ("LIVE", "TEST", "SIMULATED", "LEGACY", "AUTO"), "Invalid payment mode")
    sales = sale_rows()
    cols = sales.c
    modes = set(db.session.scalars(select(cols.mode).where(cols.paid >= start, cols.paid < stop).distinct()))
    if mode == "AUTO":
        mode = next((m for m in ("LIVE", "TEST", "SIMULATED", "LEGACY") if m in modes), "LIVE")
    period = select(sales).where(cols.mode == mode, cols.paid >= last, cols.paid < stop)
    current, earlier = [], []
    for row in db.session.execute(period):
        (current if local(row.paid) >= start else earlier).append(row)
    buyers = period.with_only_columns(cols.buyer)
    prior = set(db.session.scalars(select(cols.buyer).where(
        cols.mode == mode, cols.paid < last, cols.buyer.in_(buyers)).distinct()))
    metrics = summary(current, prior | {r.buyer for r in earlier})
    compare = summary(earlier, prior)
    timeline = {bucket(local(start).date()+n*DAY, grain): balance() for n in range((stop-start).days)}
    venues, events, tiers = defaultdict(balance), defaultdict(balance), defaultdict(balance)
    hours = [0] * 24
    for r in current:
        when = local(r.paid)
        hours[when.hour] += 1
        for target in (timeline[bucket(when.date(), grain)], venues[r.vid, r.venue], events[r.eid, r.event]):
            add(target, r.gross, r.payment == "REFUNDED")
    items = (select(ShowSeat.category, BookingItem.unit_price, cols.payment)
             .select_from(sales).join(BookingItem, BookingItem.booking_id == cols.bid)
             .join(ShowSeat, ShowSeat.id == BookingItem.show_seat_id)
             .where(cols.mode == mode, cols.paid >= start, cols.paid < stop))
    for tier, price, state in db.session.execute(items):
        add(tiers[tier], price, state == "REFUNDED")
    def ranked(groups):
        return sorted([dict(id=k[0], name=k[1], **v) for k, v in groups.items()],
                      key=lambda x: x["net"], reverse=True)
    return dict(mode=mode, modes=sorted(modes), grain=grain, metrics=metrics, comparison=compare,
                previous_start=local(last).date().isoformat(), previous_end=(local(start).date()-DAY).isoformat(),
                hours=hours, timeline=[dict(date=k, **v) for k, v in timeline.items()],
                venues=ranked(venues), events=ranked(events),
                tiers=[dict(name=k, **v) for k, v in sorted(tiers.items())],
                **inventory(start, stop, sales, mode))
