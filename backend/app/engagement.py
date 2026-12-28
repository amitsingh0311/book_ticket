"""Private customer workspace. Derive current notices from source records."""
from collections import Counter
from datetime import timedelta, timezone

from flask import Blueprint, g, request
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload, selectinload

from app.auth.routes import require_access_token
from app.bookings.offers import uses
from app.catalogue.routes import event_response
from app.extensions import db
from app.models import Auditorium, Booking, Event, Show, User, Venue
from app.models.bookings import Promotion, utc_now

engagement = Blueprint("engagement", __name__, url_prefix="/api/v1/me")
DEFAULTS = dict(reminders=True, recommendations=True, offer_alerts=False)


class SavedEvent(db.Model):
    __tablename__ = "saved_events"
    user_id = db.Column(db.ForeignKey("users.id"), primary_key=True)
    event_id = db.Column(db.ForeignKey("events.id"), primary_key=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)


class InboxSettings(db.Model):
    __tablename__ = "inbox_settings"
    user_id = db.Column(db.ForeignKey("users.id"), primary_key=True)
    preferences = db.Column(db.JSON, nullable=False, default=dict)
    seen = db.Column(db.JSON, nullable=False, default=list)


@engagement.before_request
def authorize():
    if request.method != "OPTIONS":
        return require_access_token()


@engagement.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response


def lock_customer():
    uid = g.current_user.id
    db.session.scalar(select(User.id).where(User.id == uid).with_for_update())
    return uid


@engagement.route("/saved/<int:event_id>", methods=["PUT", "DELETE"])
def save(event_id):
    uid = lock_customer()
    item = db.session.get(SavedEvent, (uid, event_id))
    saving = request.method == "PUT"
    if saving:
        event = db.session.get(Event, event_id)
        if not event or event.status != "ACTIVE":
            return {"error": {"message": "Event unavailable."}}, 404
        if not item:
            db.session.add(SavedEvent(user_id=uid, event_id=event_id))
    elif item:
        db.session.delete(item)
    db.session.commit()
    return {"saved": saving}


@engagement.patch("/inbox")
def update():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body or body.keys() - (DEFAULTS.keys() | {"seen"}):
        return {"error": {"message": "Invalid settings."}}, 400
    seen = body.pop("seen", [])
    if (not isinstance(seen, list) or len(seen) > 100 or
            any(not isinstance(key, str) or len(key) > 150 for key in seen) or
            any(type(value) is not bool for value in body.values())):
        return {"error": {"message": "Invalid settings."}}, 400
    uid = lock_customer()
    item = db.session.get(InboxSettings, uid) or InboxSettings(user_id=uid)
    item.preferences = {**(item.preferences or {}), **body}
    item.seen = list(dict.fromkeys(seen + (item.seen or [])))[:500]
    db.session.add(item)
    db.session.commit()
    return {"ok": True}


def utc(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def available_offers(uid, now, shows):
    used = uses(now)
    returning = db.session.scalar(used.where(Booking.user_id == uid).limit(1)) is not None
    counts = used.where(Booking.promotion_id.is_not(None)).with_only_columns(
        Booking.promotion_id, func.count(Booking.id).label("total")
    ).group_by(Booking.promotion_id).subquery()
    query = (select(Promotion, Venue).join(Venue, Venue.id == Promotion.venue_id)
             .outerjoin(counts, counts.c.promotion_id == Promotion.id)
             .where(Promotion.active, Promotion.discoverable, Promotion.expires_at > now,
                    func.coalesce(counts.c.total, 0) < Promotion.max_uses)
             .order_by(Promotion.expires_at))
    offers = []
    for p, venue in db.session.execute(query):
        if p.first_only and returning:
            continue
        eligible = shows.get(venue.id, {})
        if not eligible or (p.event_id and p.event_id not in eligible):
            continue
        eid = p.event_id or next(iter(eligible))
        offers.append(dict(id=p.id, code=p.code, venue=venue.name, city=venue.city,
                           venue_id=venue.id, event_id=p.event_id, example=eid, title=eligible[eid],
                           minimum=str(p.minimum), kind=p.kind, value=str(p.value),
                           first_only=p.first_only, expires_at=utc(p.expires_at).isoformat()))
    return offers


@engagement.get("/feed")
def feed():
    uid = g.current_user.id
    now = utc_now()
    settings = db.session.get(InboxSettings, uid)
    prefs = {**DEFAULTS, **(settings.preferences if settings else {})}
    seen = set(settings.seen if settings else [])
    saved = db.session.scalars(select(Event).join(SavedEvent).where(
        SavedEvent.user_id == uid).order_by(SavedEvent.created_at.desc())).all()
    exclude = {event.id for event in saved}
    tastes = Counter(event.category for event in saved)
    alerts, reminders = [], []
    history = (select(Booking).join(Show).where(Booking.user_id == uid,
               Booking.status.in_(["CONFIRMED", "CANCELLED"]),
               (Booking.updated_at >= now - timedelta(days=30)) | (Show.starts_at > now))
               .options(joinedload(Booking.show).joinedload(Show.event),
                        joinedload(Booking.show).joinedload(Show.auditorium).joinedload(Auditorium.venue),
                        selectinload(Booking.payments)).order_by(Booking.updated_at.desc()))
    for b in db.session.scalars(history):
        show = b.show
        event = show.event
        start = utc(show.starts_at)
        info = dict(title=event.title, booking_id=b.id, venue=show.auditorium.venue.name,
                    starts_at=start.isoformat(), ends_at=utc(show.ends_at).isoformat())
        if b.status == "CONFIRMED":
            tastes[event.category] += 1
            if start > now:
                exclude.add(event.id)
            if prefs["reminders"] and show.status == "SCHEDULED" and now < start <= now + timedelta(days=1):
                reminders.append(dict(info, key=f"soon-{b.id}-{start.isoformat()}", label="Starting soon"))
        label = "Booking confirmed" if b.status == "CONFIRMED" else "Booking cancelled"
        if b.status == "CANCELLED" and any(p.status == "REFUNDED" and p.refund_reason == "CANCELLED" for p in b.payments):
            label = "Refund completed"
        alerts.append(dict(info, key=f"{b.id}-{label}", label=label))

    open_shows = (select(Event, Auditorium.venue_id, func.min(Show.starts_at))
                  .join(Show, Show.event_id == Event.id).join(Auditorium)
                  .where(Event.status == "ACTIVE", Show.status == "SCHEDULED",
                         Show.booking_opens_at <= now, Show.booking_closes_at > now, Show.starts_at > now)
                  .group_by(Event.id, Auditorium.venue_id).order_by(func.min(Show.starts_at), Event.id))
    shows, candidates = {}, {}
    for event, venue, _ in db.session.execute(open_shows):
        shows.setdefault(venue, {})[event.id] = event.title
        if event.id not in exclude:
            candidates[event.id] = event
    picks = []
    if prefs["recommendations"]:
        ranked = sorted(candidates.values(), key=lambda event: -tastes[event.category])
        picks = [dict(event_response(e), matched=bool(tastes[e.category])) for e in ranked[:6]]
    offers = available_offers(uid, now, shows)
    notices = sorted(reminders, key=lambda row: row["starts_at"]) + alerts[:30]
    if prefs["offer_alerts"]:
        notices.extend(dict(key=f"offer-{o['id']}", title=o["code"], label="Venue offer",
                            venue=o["venue"], offer_id=o["id"]) for o in offers[:10])
    for notice in notices:
        notice["read"] = notice["key"] in seen
    return dict(saved=[event_response(e) for e in saved], picks=picks, offers=offers,
                notices=notices[:100], preferences=prefs)
