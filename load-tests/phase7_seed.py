"""Run only in the disposable Phase 7 API container."""
import json
import os
from uuid import uuid4
from datetime import datetime, timedelta, timezone

from app.auth.routes import create_token
from app.extensions import db
from app.factory import create_app
from app.models import Auditorium, Event, Seat, Show, ShowSeat, User, Venue

if os.getenv("PHASE7_EMPTY_DB") != "yes":
    raise RuntimeError("Disposable database required")
with create_app().app_context():
    supplement = os.getenv("PHASE7_SUPPLEMENT") == "yes"
    if supplement and not db.session.scalar(db.select(Event.id).where(Event.title == "Phase Seven")):
        raise RuntimeError("Missing benchmark")
    if not supplement and (db.session.scalar(db.select(User.id)) or db.session.scalar(db.select(Show.id))):
        raise RuntimeError("Expected empty database")
    venue = Venue(name="Load", city="Test", address="Test")
    room = Auditorium(name="Hall", venue=venue)
    room.seats = [Seat(row_label=str(i // 20), seat_number=i % 20 + 1) for i in range(201)]
    event = Event(title="Phase Seven", category="MUSIC", description="Test", language="English", duration_minutes=120)
    now = datetime.now(timezone.utc)
    show = Show(event=event, auditorium=room, starts_at=now+timedelta(days=1),
                ends_at=now+timedelta(hours=26), booking_opens_at=now-timedelta(minutes=1),
                booking_closes_at=now+timedelta(hours=23))
    show.show_seats = [ShowSeat(seat=seat, price="250.00") for seat in room.seats]
    prefix = uuid4().hex if supplement else "vu"
    users = [User(email=f"{prefix}{i}@example.invalid", full_name=f"User {i}") for i in range(1000)]
    db.session.add_all([show, *users])
    db.session.flush()
    data = dict(show=show.id, seats=[s.id for s in show.show_seats],
                tokens=[create_token(u.id, "access", timedelta(hours=1)) for u in users])
    db.session.commit()
    if supplement:
        from concurrent.futures import ThreadPoolExecutor
        import requests

        def prepare(i):
            headers = {"Authorization": "Bearer " + data["tokens"][i], "Idempotency-Key": f"prepare-{i}"}
            def post(path, body):
                r = requests.post("http://localhost:5000/api/v1/" + path, json=body, headers=headers, timeout=20)
                r.raise_for_status()
                return r.json()
            hold = post(f"shows/{data['show']}/holds", {"show_seat_ids": [data["seats"][101+i]]})
            booking = post("bookings", {"hold_id": hold["hold_id"]})
            payment = post("payments", {"booking_id": booking["booking_id"]})
            assert payment["provider"] == "SIMULATED"
            return payment["payment_id"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            data["payments"] = list(pool.map(prepare, range(100)))
    with open("/tmp/extra.json" if supplement else "/tmp/phase7.json", "w") as f:
        json.dump(data, f)
