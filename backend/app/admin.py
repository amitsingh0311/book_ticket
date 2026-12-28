"""Venue-scoped catalogue operations and read-only management reports."""

import re
from collections import Counter
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from flask import Blueprint, current_app, request, g
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from app.auth.routes import require_admin
from app.catalogue.routes import (
    EventWriteRequest,
    VenueWriteRequest,
    AuditoriumWriteRequest,
    ShowWriteRequest,
    event_response,
    show_response,
)
from app.models import Venue, Auditorium, Show, Event, Booking, BookingItem, Payment, User, Seat
from app.models.catalogue import Assignment, Audit
from app.extensions import db
from app.common.cache import cache_delete_pattern

catalogue_admin = Blueprint("catalogue_admin", __name__, url_prefix="/api/v1/admin")
management = Blueprint("management", __name__, url_prefix="/api/v1/admin")
session = db.session
select = db.select
models = {"venues": Venue, "events": Event, "auditoriums": Auditorium, "shows": Show}


class Problem(Exception):
    def __init__(self, message="Record not found", status=404):
        self.message = message
        self.status = status


def check(condition, message, status=400):
    if not condition:
        raise Problem(message, status)


def authorize():
    # Browser preflights carry no bearer token. Return only route metadata.
    if request.method == "OPTIONS":
        return current_app.make_default_options_response()
    failure = require_admin()
    if failure:
        return failure
    g.root = g.current_user.role == "SUPER_ADMIN"
    g.scope = list(
        session.scalars(
            select(Assignment.venue_id).where(Assignment.user_id == g.current_user.id)
        )
    )
    if not g.root and not g.scope:
        raise Problem("Venue assignment required", 403)


def handle(error):
    session.rollback()
    if isinstance(error, Problem):
        message, status = error.message, error.status
    elif isinstance(error, IntegrityError):
        message, status = "Record conflicts with existing data", 409
    else:
        message, status = "Invalid fields, price or dates", 400
    return {
        "error": {
            "code": {403: "FORBIDDEN", 404: "NOT_FOUND", 409: "CONFLICT"}.get(
                status, "VALIDATION_ERROR"
            ),
            "message": message,
        }
    }, status


for bp in (catalogue_admin, management):
    bp.before_request(authorize)
    for exc in (Problem, IntegrityError, ValueError, ZoneInfoNotFoundError):
        bp.register_error_handler(exc, handle)


def data():
    body = request.get_json(silent=True)
    check(isinstance(body, dict), "Expected a JSON object")
    return body


def scope(venue):
    if not g.root and venue not in g.scope:
        raise Problem()


def restrict(query, column, global_events=False):
    chosen = request.args.get("venue_id")
    if chosen:
        scope(int(chosen))
        allowed = column == int(chosen)
    elif not g.root:
        allowed = column.in_(g.scope)
    else:
        return query
    return query.where(allowed | column.is_(None) if global_events else allowed)


def audit(action, item, venue, before, after):
    session.add(
        Audit(
            actor_id=g.current_user.id,
            action=action,
            entity_id=item.id,
            venue_id=venue,
            changes={"before": before, "after": after},
        )
    )
    session.commit()


TIERS = ("STANDARD", "SILVER", "GOLD", "PLATINUM", "RECLINER")


def layout_record(seat):
    return dict(id=seat.id, label=f"{seat.row_label}{seat.seat_number}",
                row_label=seat.row_label, seat_number=seat.seat_number,
                category=seat.category, active=seat.active,
                accessible=seat.accessible, aisle_after=seat.aisle_after)


def change_layout(room, changes):
    seats = {s.id: s for s in room.seats}
    check(isinstance(changes, list) and 0 < len(changes) <= len(seats), "Invalid layout changes")
    seen = set()
    before, after = [], []
    for change in changes:
        check(isinstance(change, dict) and type(change.get("seat_id")) is int, "Invalid seat")
        seat = seats.get(change["seat_id"])
        check(seat and seat.id not in seen, "Seat missing or repeated")
        seen.add(seat.id)
        fields = set(change) - {"seat_id", "original"}
        check(fields and fields <= {"active", "accessible", "aisle_after", "category"}, "Invalid seat fields")
        record = layout_record(seat)
        if "original" in change:
            check(change["original"] == record, "Layout changed. Refresh before editing.", 409)
        before.append(record)
        for key in fields:
            value = change[key]
            if key == "category":
                check(value in TIERS, "Unknown seat category")
            else:
                check(isinstance(value, bool), "Seat flags must be boolean")
            setattr(seat, key, value)
        after.append(layout_record(seat))
    return before, after


def serialize(item):
    if isinstance(item, Event):
        return dict(event_response(item), venue_id=item.venue_id)
    if isinstance(item, Venue):
        return dict(
            id=item.id,
            name=item.name,
            city=item.city,
            address=item.address,
            timezone=item.timezone,
        )
    if isinstance(item, Auditorium):
        return dict(
            id=item.id,
            name=item.name,
            venue_id=item.venue_id,
            seat_count=sum(s.active for s in item.seats),
            tiers=dict(Counter(s.category for s in item.seats if s.active)),
        )
    available = [s for s in item.show_seats if s.status != "BLOCKED"]
    prices = {s.category: str(s.price) for s in available}
    return dict(
        show_response(item),
        venue_id=item.auditorium.venue_id,
        auditorium_id=item.auditorium_id,
        seat_count=len(available),
        tiers=dict(Counter(s.category for s in available)),
        tier_prices={key: value for key, value in prices.items() if key != "STANDARD"},
        price=prices.get("STANDARD", min(prices.values(), key=Decimal, default="0")),
    )


def catalogue_query(kind):
    if kind == "shows":
        return restrict(select(Show).join(Auditorium), Auditorium.venue_id)
    model = models[kind]
    return restrict(
        select(model),
        Venue.id if kind == "venues" else model.venue_id,
        kind == "events",
    )


def fetch(kind, uid, lock=False):
    model = models[kind]
    query = catalogue_query(kind).where(model.id == uid)
    if lock:
        query = query.with_for_update(of=model)
    item = session.scalar(query)
    if not item:
        raise Problem()
    return item


@catalogue_admin.get("/<any(events,venues,auditoriums,shows):kind>")
@catalogue_admin.get("/<any(events,venues,auditoriums,shows):kind>/<int:uid>")
def catalogue(kind, uid=None):
    if uid:
        return {kind[:-1]: serialize(fetch(kind, uid))}
    q = catalogue_query(kind).order_by(models[kind].id.desc())
    if kind == "shows":
        q = q.options(
            selectinload(Show.show_seats),
            selectinload(Show.event),
            selectinload(Show.auditorium).selectinload(Auditorium.venue),
        )
    if kind == "auditoriums":
        q = q.options(selectinload(Auditorium.seats))
    return {"items": [serialize(x) for x in session.scalars(q)]}


def schedule(item, body):
    fields = ShowWriteRequest.model_validate(body)
    event = fetch("events", fields.event_id, True)
    room = fetch("auditoriums", fields.auditorium_id, True)
    check(
        event.status == "ACTIVE" and event.venue_id in (None, room.venue_id),
        "Event unavailable at this venue",
        409,
    )
    start, end = fields.starts_at, fields.ends_at
    opened, closed = fields.booking_opens_at, fields.booking_closes_at
    check(all(t.tzinfo for t in (start, end, opened, closed)), "Timezone required")
    check(
        start > datetime.now(timezone.utc) and start < end and opened < closed <= start,
        "Check show times and booking window",
    )
    check(0 < Decimal(fields.price) < 100000000, "Invalid price")
    overlap = select(Show.id).where(
        Show.auditorium_id == room.id,
        Show.status == "SCHEDULED",
        Show.starts_at < end,
        Show.ends_at > start,
    )
    if item:
        check(
            item.auditorium_id == room.id and item.event_id == event.id,
            "Cannot change screen or event",
        )
        overlap = overlap.where(Show.id != item.id)
    check(not session.scalar(overlap), "Screen already scheduled at this time", 409)
    if not item:
        item = Show(event_id=event.id, auditorium_id=room.id)
        from app.models import ShowSeat

        item.show_seats = [
            ShowSeat(seat=seat, price=fields.price, category=seat.category,
                     accessible=seat.accessible, aisle_after=seat.aisle_after,
                     status="AVAILABLE" if seat.active else "BLOCKED")
            for seat in room.seats
        ]
        check(any(s.active for s in room.seats), "Screen has no active seats")
        session.add(item)
    used = {s.category for s in item.show_seats if s.status != "BLOCKED"}
    for tier, amount in fields.tier_prices.items():
        check(tier in used and tier in TIERS[1:], "Invalid tier for this screen")
        check(re.fullmatch(r"[0-9]{1,8}(\.[0-9]{1,2})?", amount) and Decimal(amount) > 0,
              "Use a positive INR price with at most two decimal places")
    for seat in item.show_seats:
        new_price = Decimal(fields.tier_prices.get(seat.category, fields.price))
        if seat.id and seat.price != new_price:
            seat.version += 1
        seat.price = new_price
    item.starts_at, item.ends_at, item.booking_opens_at, item.booking_closes_at = (
        start,
        end,
        opened,
        closed,
    )
    return item


def editable(show):
    check(
        show.status == "SCHEDULED"
        and show.starts_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc),
        "Only upcoming shows can change",
        409,
    )
    check(
        not session.scalar(
            select(Payment.id)
            .join(Booking)
            .where(
                Booking.show_id == show.id,
                (Payment.status == "SUCCESS") | Payment.status.like("REFUND%"),
            )
        )
        and all(s.status in ("AVAILABLE", "BLOCKED") for s in show.show_seats)
        and not session.scalar(
            select(Booking.id).where(
                Booking.show_id == show.id,
                Booking.status.in_(["CONFIRMED", "CANCELLED", "PENDING_PAYMENT"]),
            )
        ),
        "Show has holds, sales or pending payments",
        409,
    )


@catalogue_admin.post("/<any(events,venues,auditoriums,shows):kind>")
@catalogue_admin.patch("/<any(events,venues,auditoriums,shows):kind>/<int:uid>")
@catalogue_admin.delete("/<any(events):kind>/<int:uid>")
@catalogue_admin.post("/<any(shows):kind>/<int:uid>/cancel")
def write(kind, uid=None):
    item = fetch(kind, uid, True) if uid else None
    before = serialize(item) if item else {}
    remove = request.method == "DELETE" or request.path.endswith("/cancel")
    body = {} if remove else {**before, **data()}
    if kind == "events":
        venue = item.venue_id if item else body.get("venue_id")
        check(g.root or venue is not None, "Global events require super admin", 403)
        if venue is not None:
            fetch("venues", venue)
        if remove:
            check(
                not session.scalar(
                    select(Show.id).where(
                        Show.event_id == uid,
                        Show.status == "SCHEDULED",
                        Show.ends_at > datetime.now(timezone.utc),
                    )
                ),
                "Cancel upcoming shows first",
                409,
            )
            item.status = "INACTIVE"
        else:
            fields = EventWriteRequest.model_validate(body)
            check(fields.venue_id == venue, "Cannot transfer event ownership")
            item = item or Event()
            for k, v in fields.model_dump().items():
                setattr(item, k, v)
    elif kind == "venues":
        check(g.root or uid, "Only super admins can add venues", 403)
        fields = VenueWriteRequest.model_validate(body)
        ZoneInfo(fields.timezone)
        item = item or Venue()
        for k, v in fields.model_dump().items():
            setattr(item, k, v)
    elif kind == "auditoriums":
        if item:
            check(
                isinstance(body["name"], str) and 0 < len(body["name"].strip()) <= 100,
                "Invalid name",
            )
            item.name = body["name"].strip()
            if body.get("changes"):
                before["layout"], layout_after = change_layout(item, body["changes"])
        else:
            fields = AuditoriumWriteRequest.model_validate(body)
            fetch("venues", fields.venue_id)
            rows = [r.strip().upper() for r in fields.row_labels]
            check(
                len(set(rows)) == len(rows) and all(0 < len(r) <= 10 for r in rows),
                "Duplicate or invalid rows",
            )
            item = Auditorium(venue_id=fields.venue_id, name=fields.name)
            item.seats = [
                Seat(row_label=r, seat_number=i + 1)
                for r in rows
                for i in range(fields.seats_per_row)
            ]
    else:
        if item:
            editable(item)
        if remove:
            item.status = "CANCELLED"
        else:
            item = schedule(item, body)
    session.add(item)
    session.flush()
    after = serialize(item)
    if "layout" in before:
        after["layout"] = layout_after
    audit(
        kind + (".cancel" if remove else ".edit" if uid else ".create"),
        item,
        item.id if kind == "venues" else after.get("venue_id"),
        before,
        after,
    )
    cache_delete_pattern("catalogue:*")
    if request.method == "DELETE":
        return "", 204
    return {
        kind[:-1]: after,
        "seat_count": after.get("seat_count"),
    }, 200 if uid else 201


@catalogue_admin.route("/auditoriums/<int:uid>/seats", methods=["GET", "PATCH"])
def seats(uid):
    room = fetch("auditoriums", uid, request.method == "PATCH")
    if request.method == "PATCH":
        body = data()
        before, after = change_layout(room, body.get("changes", [body]))
        audit("screen.layout", room, room.venue_id, before, after)
    return {
        "items": [
            layout_record(s)
            for s in sorted(room.seats, key=lambda s: s.id)
        ]
    }


@management.route("/administrators", methods=["GET", "POST"])
@management.route("/administrators/<int:uid>", methods=["PATCH", "DELETE"])
def admins(uid=None):
    check(g.root, "Super admin required", 403)
    if request.method == "GET":
        return {
            "items": [
                dict(
                    id=u.id,
                    email=u.email,
                    venue_ids=list(
                        session.scalars(
                            select(Assignment.venue_id).where(
                                Assignment.user_id == u.id
                            )
                        )
                    ),
                )
                for u in session.scalars(select(User).where(User.role == "VENUE_ADMIN"))
            ]
        }
    body = {} if request.method == "DELETE" else data()
    user = session.scalar(
        select(User)
        .where(
            User.id == uid
            if uid
            else User.email == str(body.get("email", "")).strip().lower()
        )
        .with_for_update()
    )
    if not user:
        raise Problem("Account not found")
    check(user.role != "SUPER_ADMIN", "Operator access cannot be changed here", 403)
    if uid:
        check(user.role == "VENUE_ADMIN", "Not a venue admin", 404)
    ids = body.get("venue_ids", [])
    check(isinstance(ids, list) and all(type(i) is int for i in ids), "Invalid venues")
    if request.method != "DELETE":
        check(
            user.status == "ACTIVE" and user.password_hash, "Verified account required"
        )
        check(
            ids
            and len(set(ids)) == len(ids)
            and len(list(session.scalars(select(Venue.id).where(Venue.id.in_(ids)))))
            == len(ids),
            "Choose valid venues",
        )
    old = list(
        session.scalars(
            select(Assignment.venue_id).where(Assignment.user_id == user.id)
        )
    )
    if not uid:
        ids = sorted(set(ids + old))
    session.execute(db.delete(Assignment).where(Assignment.user_id == user.id))
    session.add_all([Assignment(user_id=user.id, venue_id=i) for i in ids])
    user.role = "VENUE_ADMIN" if ids else "CUSTOMER"
    audit("admin.assign", user, None, old, ids)
    return {"id": user.id, "venue_ids": ids}


@management.get("/audit-logs")
def logs():
    q = restrict(select(Audit), Audit.venue_id).order_by(Audit.id.desc())
    return {
        "items": [
            dict(
                id=a.id,
                actor=a.actor_id,
                action=a.action,
                entity=a.entity_id,
                venue_id=a.venue_id,
                created=a.created_at.isoformat(),
                changes=a.changes,
            )
            for a in session.scalars(q)
        ]
    }


def window(q, column):
    for key in ("from", "to"):
        if request.args.get(key):
            t = datetime.fromisoformat(request.args[key])
            check(t.tzinfo, "Timezone required")
            q = q.where(column >= t if key == "from" else column < t)
    return q


def scoped(q):
    q = restrict(
        q.join(Auditorium, Show.auditorium_id == Auditorium.id), Auditorium.venue_id
    )
    if request.args.get("event_id"):
        q = q.where(Show.event_id == int(request.args["event_id"]))
    return q


def payments():
    return scoped(select(Payment).join(Booking).join(Show, Booking.show_id == Show.id))


@management.get("/analytics")
def analytics():
    from app.analytics import report
    return report()


@management.patch("/analytics/shows/<int:uid>/cost")
def show_cost(uid):
    item = fetch("shows", uid, True)
    body = data()
    check("cost" in body, "Supply a cost in INR or null")
    value = body["cost"]
    check(value is None or (isinstance(value, str) and
          re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,2})?", value)), "Enter a non-negative INR amount")
    before = str(item.reported_cost) if item.reported_cost is not None else None
    item.reported_cost = Decimal(value) if value is not None else None
    audit("show.cost", item, item.auditorium.venue_id, before, value)
    return {"cost": value}


def bookings():
    return scoped(select(Booking).join(Show, Booking.show_id == Show.id))


@management.get("/<any(bookings,payments,refunds):kind>")
def history(kind):
    sales = kind == "bookings"
    q = bookings() if sales else payments()
    if kind == "refunds":
        q = q.where(Payment.status.like("REFUND%"))
    model = Booking if sales else Payment
    q = window(q, model.created_at if kind != "refunds" else Payment.updated_at)
    items = []
    for row in session.scalars(q.order_by(model.created_at.desc())):
        b = row if sales else row.booking
        email = session.get(User, b.user_id).email
        items.append(
            dict(
                id=row.id,
                reference=b.booking_reference,
                customer=email[:1] + "***@" + email.split("@")[-1],
                venue=b.show.auditorium.venue.name,
                event=b.show.event.title,
                seats=", ".join(i.seat_label for i in b.items),
                status=row.status,
                payments=", ".join(p.status for p in b.payments),
                amount=str(row.amount),
                provider=", ".join(p.provider for p in b.payments),
                created=row.created_at.isoformat(),
                updated=row.updated_at.isoformat(),
            )
        )
    return {"items": items}


@management.get("/dashboard")
def dashboard():
    gross = refunds = 0
    pending = failed = 0
    daily = {}

    def day(t):
        t = t.astimezone(ZoneInfo("Asia/Kolkata"))
        return daily.setdefault(
            t.date().isoformat(), dict(date=t.date().isoformat(), sales=0, bookings=0)
        )

    for p in session.scalars(window(payments(), Payment.created_at)):
        if p.status == "SUCCESS" or p.status.startswith("REFUND"):
            gross += p.amount
            day(p.created_at)["sales"] += float(p.amount)
    for p in session.scalars(
        window(payments(), Payment.updated_at).where(Payment.status.like("REFUND%"))
    ):
        if p.status == "REFUNDED":
            refunds += p.amount
        elif p.status in ("REFUND_FAILED", "REFUND_REVIEW"):
            failed += 1
        else:
            pending += 1
    count = tickets = 0
    venues = Counter()
    events = Counter()
    for b in session.scalars(
        window(bookings(), Booking.created_at)
        .where(Booking.status == "CONFIRMED")
        .options(selectinload(Booking.items))
    ):
        count += 1
        day(b.created_at)["bookings"] += 1
        tickets += len(b.items)
        venues[b.show.auditorium.venue.name] += len(b.items)
        events[b.show.event.title] += len(b.items)
    q = scoped(select(Show).where(Show.status == "SCHEDULED"))
    total = sold = 0
    for show in session.scalars(
        window(q, Show.starts_at).options(selectinload(Show.show_seats))
    ):
        total += sum(s.status != "BLOCKED" for s in show.show_seats)
        sold += sum(s.status == "BOOKED" for s in show.show_seats)
    upcoming = [
        serialize(x)
        for x in session.scalars(
            q.where(Show.starts_at > datetime.now(timezone.utc))
            .order_by(Show.starts_at)
            .limit(10)
        )
    ]
    return dict(
        metrics=dict(
            gross=str(gross),
            refunded=str(refunds),
            net=str(gross - refunds),
            bookings=count,
            tickets=tickets,
            occupancy=round(100 * sold / total, 1) if total else 0,
            pending=pending,
            failed=failed,
        ),
        daily=[daily[k] for k in sorted(daily)],
        upcoming=upcoming,
        events=events.most_common(5),
        venues=venues.most_common(5),
    )

def entry_window(show):
    start, end = show.starts_at, show.ends_at
    if start.tzinfo is None:
        start, end = start.replace(tzinfo=timezone.utc), end.replace(tzinfo=timezone.utc)
    return start - timedelta(hours=1), end


@management.get("/check-in/<int:show_id>")
def attendance(show_id):
    show = fetch("shows", show_id)
    opens, closes = entry_window(show)
    valid = (select(BookingItem).join(Booking).where(
        Booking.show_id == show_id, Booking.status == "CONFIRMED",
        Booking.payments.any(Payment.status == "SUCCESS"),
        BookingItem.is_active.is_(True), BookingItem.ticket_code.is_not(None)))
    total, admitted = session.execute(valid.with_only_columns(
        db.func.count(BookingItem.id), db.func.count(BookingItem.admitted_at),
        maintain_column_froms=True)).one()
    recent = session.execute(valid.where(BookingItem.admitted_at.is_not(None))
        .order_by(BookingItem.admitted_at.desc()).limit(10)
        .with_only_columns(BookingItem.seat_label, BookingItem.admitted_at, maintain_column_froms=True))
    return dict(total=total, admitted=admitted, opens_at=opens.isoformat(), closes_at=closes.isoformat(),
                recent=[dict(seat=label, at=at.isoformat()) for label, at in recent])


@management.post("/check-in/<int:show_id>")
def admit_ticket(show_id):
    show = fetch("shows", show_id)
    code = data().get("code")
    check(isinstance(code, str) and len(code) <= 64, "Enter a ticket code")
    code = code.replace("-", "").replace(" ", "").lower()
    check(len(code) == 32 and all(c in "0123456789abcdef" for c in code), "Invalid ticket code")
    # Serialize admissions and cancellations on the same booking before reading its items.
    booking = session.scalar(select(Booking).join(BookingItem).where(
        Booking.show_id == show_id, BookingItem.ticket_code == code
    ).with_for_update(of=Booking))
    check(booking, "Ticket not found for this show", 404)
    item = next(i for i in booking.items if i.ticket_code == code)
    check(not item.admitted_at, "Already checked in · Seat " + item.seat_label, 409)
    check(show.status == "SCHEDULED" and booking.status == "CONFIRMED" and item.is_active
          and any(p.status == "SUCCESS" for p in booking.payments),
          "Ticket is no longer valid", 409)
    opens, closes = entry_window(show)
    now = datetime.now(timezone.utc)
    check(now >= opens, "Entry opens one hour before showtime", 409)
    check(now < closes, "Ticket has expired", 409)
    item.admitted_at, item.admitted_by = now, g.current_user.id
    seat = item.seat_label
    audit("ticket.admit", item, show.auditorium.venue_id, None,
          {"show_id": show_id, "seat": seat, "at": now.isoformat()})
    return dict(seat=seat, admitted_at=now.isoformat())


@management.get("/finance")
def finance():
    """Group payment cohorts by original creation time. Never blend live and test amounts."""
    query = window(payments(), Payment.created_at).options(selectinload(Payment.booking))
    totals = {}
    alerts = []
    now = datetime.now(timezone.utc)
    for p in session.scalars(query.order_by(Payment.created_at.desc())):
        mode = "SIMULATED" if p.provider == "SIMULATED" else p.gateway_mode or "LEGACY"
        group = totals.setdefault(mode, dict(gross=Decimal(0), refunded=Decimal(0), pending=Decimal(0),
                                            outstanding=Decimal(0), failed=0, count=0))
        group["count"] += 1
        if p.status == "SUCCESS" or p.status.startswith("REFUND"):
            group["gross"] += p.amount
        if p.status == "REFUNDED":
            group["refunded"] += p.amount
        elif p.status.startswith("REFUND"):
            group["outstanding"] += p.amount
        elif p.status == "INITIATED":
            group["pending"] += p.amount
        elif p.status == "FAILED":
            group["failed"] += 1

        issue = p.check_issue
        if p.amount != p.booking.amount or p.currency != p.booking.currency:
            issue = "AMOUNT_MISMATCH"
        elif p.status in ("REFUND_REVIEW", "REFUND_FAILED") or (p.status == "REFUND_REQUIRED" and not p.refund_due_at):
            issue = "REFUND_REVIEW" if p.status == "REFUND_REQUIRED" else p.status
        elif p.status == "SUCCESS" and p.booking.status != "CONFIRMED" and (
            now - p.updated_at.replace(tzinfo=timezone.utc) > timedelta(minutes=2)
        ):
            issue = "CAPTURE_WITHOUT_CONFIRMATION"
        elif p.status in ("REFUND_INITIATED", "REFUND_PROCESSING", "REFUND_REQUIRED") and (
            not p.refund_due_at or p.refund_due_at.replace(tzinfo=timezone.utc) < now - timedelta(minutes=5)
        ):
            issue = "REFUND_OVERDUE"
        elif p.status == "INITIATED" and p.provider == "RAZORPAY" and (
            not p.check_due_at or p.check_due_at.replace(tzinfo=timezone.utc) < now - timedelta(minutes=5)
        ):
            issue = "LOOKUP_OVERDUE"
        if issue:
            alerts.append(dict(payment_id=p.id, reference=p.booking.booking_reference, amount=str(p.amount),
                               mode=mode, status=p.status, issue=issue,
                               checked=p.checked_at.isoformat() if p.checked_at else None))
    for row in totals.values():
        row["net"] = row["gross"] - row["refunded"]
    return dict(groups=totals, alerts=alerts, as_of=now.isoformat())



@management.post("/promotions")
def publish_promotion():
    from pydantic import BaseModel, Field, AwareDatetime, ValidationError
    from app.models.bookings import Promotion

    class Campaign(BaseModel):
        venue_id: int = Field(gt=0, le=2147483647)
        event_id: int | None = Field(default=None, gt=0, le=2147483647)
        code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{2,23}$")
        kind: str = Field(pattern="^(FIXED|PERCENT)$")
        value: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
        minimum: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
        max_uses: int = Field(gt=0, le=1000000)
        discoverable: bool = False
        first_only: bool
        expires_at: AwareDatetime

    try:
        fields = Campaign.model_validate(data())
    except ValidationError as exc:
        error = exc.errors()[0]
        raise Problem(f"Invalid {error['loc'][0]} - {error['msg']}", 400)
    fetch("venues", fields.venue_id)
    if fields.event_id:
        event = fetch("events", fields.event_id)
        check(event.venue_id in (None, fields.venue_id), "Choose an event at this venue")
    check(fields.expires_at > datetime.now(timezone.utc), "Choose a future expiry")
    check(fields.kind != "PERCENT" or fields.value < 100, "Percentage must be below 100")
    item = Promotion(**fields.model_dump())
    session.add(item)
    session.flush()
    audit("CREATE_PROMOTION", item, item.venue_id, None, fields.model_dump(mode="json"))
    return {"id": item.id}, 201


@management.patch("/promotions/<int:uid>")
def toggle_promotion(uid):
    from app.models.bookings import Promotion
    item = session.scalar(restrict(select(Promotion), Promotion.venue_id)
                          .where(Promotion.id == uid).with_for_update())
    if not item:
        raise Problem()
    active = data().get("active")
    check(isinstance(active, bool), "Set active to true or false")
    before = item.active
    item.active = active
    audit("UPDATE_PROMOTION", item, item.venue_id, {"active": before}, {"active": active})
    return {"active": active}


@management.get("/promotions")
def promotions():
    from sqlalchemy import case, func
    from app.analytics import sale_rows
    from app.bookings.offers import uses
    from app.models.bookings import Promotion

    now = datetime.now(timezone.utc)
    reserved = restrict(uses(now).join(Show, Booking.show_id == Show.id).join(Auditorium),
                        Auditorium.venue_id).where(Booking.promotion_id.is_not(None))
    counts = dict(session.execute(reserved.with_only_columns(
        Booking.promotion_id, func.count(Booking.id)).group_by(Booking.promotion_id)).all())
    sales = sale_rows().c
    metrics = {}
    query = select(sales.promo, sales.mode, func.count(), func.sum(sales.saving),
                   func.sum(case((sales.payment == "REFUNDED", 0), else_=sales.gross))
                   ).where(sales.promo.is_not(None)).group_by(sales.promo, sales.mode)
    for pid, mode, orders, savings, net in session.execute(query):
        metrics.setdefault(pid, []).append(dict(mode=mode, orders=orders,
                                                savings=str(savings), net=str(net)))
    promos = restrict(select(Promotion), Promotion.venue_id).order_by(Promotion.id.desc())
    return {"items": [dict(id=p.id, code=p.code, kind=p.kind, value=str(p.value),
                           minimum=str(p.minimum), active=p.active, first_only=p.first_only, discoverable=p.discoverable,
                           venue_id=p.venue_id, event_id=p.event_id, max_uses=p.max_uses,
                           expires_at=(p.expires_at if p.expires_at.tzinfo else
                                       p.expires_at.replace(tzinfo=timezone.utc)).isoformat(),
                           used=counts.get(p.id, 0), sales=metrics.get(p.id, []))
                      for p in session.scalars(promos)]}
