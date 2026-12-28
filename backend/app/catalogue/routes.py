"""Read APIs for events and scheduled shows."""

from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import joinedload

from app.common.cache import cache_get, cache_set
from app.extensions import db
from app.models import Auditorium, Event, Show, ShowSeat, Venue

catalogue_bp = Blueprint("catalogue", __name__, url_prefix="/api/v1")


class EventWriteRequest(BaseModel):
    venue_id: int | None = None
    poster_url: str | None = Field(None, max_length=2048, pattern=r"^https?://[^/ ]+")
    title: str = Field(min_length=1, max_length=250)
    description: str = Field(default="", max_length=5000)
    category: str = Field(min_length=1, max_length=50)
    language: str = Field(min_length=1, max_length=50)
    duration_minutes: int = Field(gt=0, le=1440)


class VenueWriteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=500)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)


class AuditoriumWriteRequest(BaseModel):
    venue_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=100)
    row_labels: list[str] = Field(min_length=1, max_length=26)
    seats_per_row: int = Field(gt=0, le=100)


class ShowWriteRequest(BaseModel):
    event_id: int = Field(gt=0)
    auditorium_id: int = Field(gt=0)
    starts_at: datetime
    ends_at: datetime
    booking_opens_at: datetime
    booking_closes_at: datetime
    price: str = Field(default="250.00", pattern=r"^[0-9]{1,8}(\.[0-9]{1,2})?$")
    tier_prices: dict[str, str] = Field(default_factory=dict)


def event_response(event: Event) -> dict:
    return {
        "id": event.id,
        "title": event.title,
        "poster_url": event.poster_url,
        "description": event.description,
        "category": event.category,
        "language": event.language,
        "duration_minutes": event.duration_minutes,
        "status": event.status,
    }


def show_response(show: Show) -> dict:
    def iso(value):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()

    return {
        "id": show.id,
        "event_id": show.event_id,
        "event_title": show.event.title,
        "venue": {"id": show.auditorium.venue.id, "name": show.auditorium.venue.name, "city": show.auditorium.venue.city},
        "auditorium": {"id": show.auditorium.id, "name": show.auditorium.name},
        "starts_at": iso(show.starts_at),
        "ends_at": iso(show.ends_at),
        "booking_opens_at": iso(show.booking_opens_at),
        "booking_closes_at": iso(show.booking_closes_at),
        "status": show.status,
    }


@catalogue_bp.get("/events")
def list_events():
    page = max(request.args.get("page", 1, type=int), 1)
    page_size = min(max(request.args.get("page_size", 20, type=int), 1), 100)
    cache_key = f"catalogue:events:{request.query_string.decode()}"
    cached = cache_get(cache_key)
    if cached is not None:
        return jsonify(cached), 200
    query = db.select(Event).where(Event.status == "ACTIVE")
    search = request.args.get("search", "").strip()
    if search:
        pattern = f"%{search}%"
        query = query.where(or_(Event.title.ilike(pattern), Event.description.ilike(pattern)))
    if category := request.args.get("category"):
        query = query.where(Event.category == category)
    if language := request.args.get("language"):
        query = query.where(Event.language == language)
    if city := request.args.get("city", "").strip():
        pattern = f"%{city}%"
        query = query.join(Event.shows).join(Show.auditorium).join(Auditorium.venue).where(
            Show.status == "SCHEDULED", Venue.city.ilike(pattern)
        ).distinct()

    total = db.session.scalar(db.select(db.func.count()).select_from(query.subquery()))
    events = db.session.scalars(query.order_by(Event.id).offset((page - 1) * page_size).limit(page_size)).all()
    response = {"items": [event_response(event) for event in events], "page": page, "page_size": page_size, "total": total}
    cache_set(cache_key, response, current_app.config["EVENT_CACHE_TTL_SECONDS"])
    return jsonify(response), 200


@catalogue_bp.get("/cities")
def list_cities():
    """Return cities that currently have active events with scheduled shows."""
    cities = db.session.scalars(
        db.select(Venue.city)
        .join(Auditorium)
        .join(Show)
        .join(Event)
        .where(Event.status == "ACTIVE", Show.status == "SCHEDULED")
        .distinct()
        .order_by(Venue.city)
    ).all()
    return jsonify({"items": cities}), 200


@catalogue_bp.get("/events/<int:event_id>")
def event_detail(event_id: int):
    cache_key = f"catalogue:event:{event_id}"
    cached = cache_get(cache_key)
    if cached is not None:
        return jsonify(cached), 200
    event = db.session.get(Event, event_id)
    if not event or event.status != "ACTIVE":
        return jsonify({"error": {"code": "EVENT_NOT_FOUND", "message": "Event not found."}}), 404
    response = {"event": event_response(event)}
    cache_set(cache_key, response, current_app.config["EVENT_CACHE_TTL_SECONDS"])
    return jsonify(response), 200


@catalogue_bp.get("/events/<int:event_id>/shows")
def event_shows(event_id: int):
    cache_key = f"catalogue:event:{event_id}:shows"
    cached = cache_get(cache_key)
    if cached is not None:
        return jsonify(cached), 200
    event = db.session.get(Event, event_id)
    if not event or event.status != "ACTIVE":
        return jsonify({"error": {"code": "EVENT_NOT_FOUND", "message": "Event not found."}}), 404
    shows = db.session.scalars(db.select(Show).where(Show.event_id == event_id, Show.status == "SCHEDULED").order_by(Show.starts_at)).all()
    response = {"event": event_response(event), "items": [show_response(show) for show in shows]}
    cache_set(cache_key, response, current_app.config["SHOW_CACHE_TTL_SECONDS"])
    return jsonify(response), 200


@catalogue_bp.get("/shows/<int:show_id>")
def show_detail(show_id: int):
    show = db.session.get(Show, show_id)
    if not show or show.status != "SCHEDULED" or show.event.status != "ACTIVE":
        return jsonify({"error": {"code": "SHOW_NOT_FOUND", "message": "Show not found."}}), 404
    return jsonify({"show": show_response(show)}), 200


@catalogue_bp.get("/shows/<int:show_id>/seats")
def show_seats(show_id: int):
    cache_key = f"catalogue:show:{show_id}:seats"
    cached = cache_get(cache_key)
    if cached is not None:
        return jsonify(cached), 200
    show = db.session.get(Show, show_id)
    if not show or show.status != "SCHEDULED" or show.event.status != "ACTIVE":
        return jsonify({"error": {"code": "SHOW_NOT_FOUND", "message": "Show not found."}}), 404
    inventory = db.session.scalars(
        db.select(ShowSeat).options(joinedload(ShowSeat.seat)).where(ShowSeat.show_id == show_id).order_by(ShowSeat.seat_id)
    ).all()
    response = {
        "show_id": show_id,
        "items": [
            {
                "show_seat_id": item.id,
                "seat_id": item.seat_id,
                "row_label": item.seat.row_label,
                "seat_number": item.seat.seat_number,
                "category": item.category,
                "accessible": item.accessible,
                "aisle_after": item.aisle_after,
                "price": str(item.price),
                "status": item.status,
                "version": item.version,
            }
            for item in inventory
        ],
    }
    cache_set(cache_key, response, current_app.config["SEAT_MAP_CACHE_TTL_SECONDS"])
    return jsonify(response), 200
