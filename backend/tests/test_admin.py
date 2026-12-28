import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from app.extensions import db
from app.factory import create_app
from app.models import User


@pytest.mark.parametrize("resource", ["venues", "auditoriums", "events", "dashboard"])
def test_admin_preflight_without_token(resource):
    app = create_app("testing")
    client = app.test_client()
    path = f"/api/v1/admin/{resource}"
    origin = app.config["CORS_ORIGIN"]
    response = client.options(path, headers={
        "Origin": origin,
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    })
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert "authorization" in response.headers["Access-Control-Allow-Headers"].lower()
    assert client.get(path).status_code == 401


@pytest.fixture
def admin_client():
    app = create_app("testing")
    app.extensions["redis"] = Mock()
    app.extensions["redis"].incr.return_value = 1
    app.extensions["redis"].scan_iter.return_value = iter(())
    with app.app_context():
        db.create_all()
        yield app.test_client(), app
        db.session.remove()
        db.drop_all()


def register(client, email):
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "full_name": "Catalogue Manager"}
    )
    assert response.status_code == 202
    action_token = client.application.extensions["test_email_action_tokens"][
        (email, "SET_PASSWORD")
    ]
    activated = client.post(
        "/api/v1/auth/set-password",
        json={"token": action_token, "password": "correct horse battery"},
    )
    return activated.get_json()["access_token"], activated.get_json()["user"]["id"]


def event_payload(title="New Learning Event"):
    return {
        "title": title,
        "description": "Managed by an administrator.",
        "category": "TALK",
        "language": "English",
        "duration_minutes": 90,
    }


def test_customer_cannot_manage_events(admin_client):
    client, _ = admin_client
    token, _ = register(client, "customer-admin-test@example.com")
    response = client.post(
        "/api/v1/admin/events",
        json=event_payload(),
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "ADMIN_REQUIRED"


def test_admin_can_create_update_and_deactivate_event(admin_client):
    client, app = admin_client
    token, user_id = register(client, "admin-test@example.com")
    with app.app_context():
        db.session.get(User, user_id).role = "SUPER_ADMIN"
        db.session.commit()

    headers = {"Authorization": f"Bearer {token}"}
    created = client.post("/api/v1/admin/events", json=event_payload(), headers=headers)
    assert created.status_code == 201
    event_id = created.get_json()["event"]["id"]

    updated = client.patch(
        f"/api/v1/admin/events/{event_id}",
        json=event_payload("Updated Learning Event"),
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.get_json()["event"]["title"] == "Updated Learning Event"

    removed = client.delete(f"/api/v1/admin/events/{event_id}", headers=headers)
    assert removed.status_code == 204
    assert client.get(f"/api/v1/events/{event_id}").status_code == 404


def test_admin_can_create_venue_auditorium_and_show_inventory(admin_client):
    client, app = admin_client
    token, user_id = register(client, "admin-schedule-test@example.com")
    with app.app_context():
        db.session.get(User, user_id).role = "SUPER_ADMIN"
        db.session.commit()
    headers = {"Authorization": f"Bearer {token}"}

    event = client.post(
        "/api/v1/admin/events", json=event_payload("Scheduled Event"), headers=headers
    ).get_json()["event"]
    venue = client.post(
        "/api/v1/admin/venues",
        json={
            "name": "Admin Venue",
            "city": "Bengaluru",
            "address": "1 Test Road",
            "timezone": "Asia/Kolkata",
        },
        headers=headers,
    )
    assert venue.status_code == 201
    auditorium = client.post(
        "/api/v1/admin/auditoriums",
        json={
            "venue_id": venue.get_json()["venue"]["id"],
            "name": "Screen A",
            "row_labels": ["A", "B"],
            "seats_per_row": 3,
        },
        headers=headers,
    )
    assert auditorium.status_code == 201

    start = datetime.now(timezone.utc) + timedelta(days=1)
    show = client.post(
        "/api/v1/admin/shows",
        json={
            "event_id": event["id"],
            "auditorium_id": auditorium.get_json()["auditorium"]["id"],
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(hours=2)).isoformat(),
            "booking_opens_at": (start - timedelta(days=1)).isoformat(),
            "booking_closes_at": (start - timedelta(minutes=15)).isoformat(),
            "price": "350.00",
        },
        headers=headers,
    )
    assert show.status_code == 201
    assert show.get_json()["seat_count"] == 6

    seats = client.get(f"/api/v1/shows/{show.get_json()['show']['id']}/seats")
    assert seats.status_code == 200
    assert len(seats.get_json()["items"]) == 6
    assert {seat["price"] for seat in seats.get_json()["items"]} == {"350.00"}


def test_venue_boundaries(admin_client):
    client, app = admin_client
    root, rid = register(client, "root@example.com")
    staff, sid = register(client, "staff@example.com")
    db.session.get(User, rid).role = "SUPER_ADMIN"
    db.session.commit()
    r = {"Authorization": "Bearer " + root}
    h = {"Authorization": "Bearer " + staff}

    def call(path, body, headers=h):
        return client.post("/api/v1/admin/" + path, json=body, headers=headers)

    for name in ("One", "Two"):
        assert (
            call(
                "venues", dict(name=name, city="Delhi", address="Street"), r
            ).status_code
            == 201
        )
    assert (
        call(
            "administrators", dict(email="staff@example.com", venue_ids=[1]), r
        ).status_code
        == 200
    )
    assert len(client.get("/api/v1/admin/venues", headers=h).json["items"]) == 1
    assert call("events", event_payload()).status_code == 403
    assert call("events", dict(event_payload(), venue_id=2)).status_code == 404
    e = call("events", dict(event_payload(), venue_id=1)).json["event"]
    screen = dict(venue_id=1, name="Hall", row_labels=["A"], seats_per_row=2)
    assert call("auditoriums", screen).status_code == 201
    assert call("auditoriums", dict(screen, venue_id=2), r).status_code == 201
    start = datetime.now(timezone.utc) + timedelta(days=2)
    show = dict(
        event_id=e["id"],
        auditorium_id=1,
        starts_at=start.isoformat(),
        ends_at=(start + timedelta(hours=2)).isoformat(),
        booking_opens_at=(start - timedelta(days=1)).isoformat(),
        booking_closes_at=start.isoformat(),
    )
    assert call("shows", dict(show, auditorium_id=2), r).status_code == 409
    assert call("shows", show).status_code == 201
    assert call("shows", show).status_code == 409
    assert client.get("/api/v1/admin/dashboard", headers=h).status_code == 200
    assert call("shows/1/cancel", {}).status_code == 200
    assert (
        client.delete(f"/api/v1/admin/administrators/{sid}", headers=r).status_code
        == 200
    )
    assert client.get("/api/v1/admin/venues", headers=h).status_code == 403


def test_concurrent_scheduling(admin_client):
    from concurrent.futures import ThreadPoolExecutor

    client, app = admin_client
    if db.engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL locking test")
    token, uid = register(client, "schedule@example.com")
    db.session.get(User, uid).role = "SUPER_ADMIN"
    db.session.commit()
    headers = {"Authorization": "Bearer " + token}

    def post(path, data):
        return app.test_client().post(
            "/api/v1/admin/" + path, headers=headers, json=data
        )

    event = post("events", event_payload()).json["event"]
    venue = post("venues", dict(name="Hall", city="Mumbai", address="Main")).json[
        "venue"
    ]
    room = post(
        "auditoriums",
        dict(venue_id=venue["id"], name="A", row_labels=["A"], seats_per_row=10),
    ).json["auditorium"]
    start = datetime.now(timezone.utc) + timedelta(days=2)
    body = dict(
        event_id=event["id"],
        auditorium_id=room["id"],
        starts_at=start.isoformat(),
        ends_at=(start + timedelta(hours=2)).isoformat(),
        booking_opens_at=(start - timedelta(days=3)).isoformat(),
        booking_closes_at=start.isoformat(),
    )
    with ThreadPoolExecutor(2) as pool:
        assert sorted(
            pool.map(lambda _: post("shows", body).status_code, range(2))
        ) == [201, 409]
    assert (
        post(
            "shows",
            dict(
                body,
                starts_at=body["ends_at"],
                ends_at=(start + timedelta(hours=4)).isoformat(),
            ),
        ).status_code
        == 201
    )
    result = client.post(
        "/api/v1/shows/1/holds",
        headers={**headers, "Idempotency-Key": "protected"},
        json={"show_seat_ids": [1]},
    )
    assert result.status_code == 201
    assert post("shows/1/cancel", {}).status_code == 409

def test_tiered_layout_snapshot_and_holds(admin_client):
    client, app = admin_client
    token, uid = register(client, "layout@example.com")
    db.session.get(User, uid).role = "SUPER_ADMIN"
    db.session.commit()
    headers = {"Authorization": "Bearer " + token}

    def post(path, body):
        return client.post("/api/v1/admin/" + path, headers=headers, json=body)

    event = post("events", event_payload()).json["event"]
    venue = post("venues", dict(name="Hall", city="Delhi", address="Main")).json["venue"]
    room = post("auditoriums", dict(venue_id=venue["id"], name="A", row_labels=["A"], seats_per_row=4)).json["auditorium"]
    path = f"/api/v1/admin/auditoriums/{room['id']}/seats"
    row = client.get(path, headers=headers).json["items"]

    def edit(*changes):
        return client.patch(path, headers=headers, json={"changes": list(changes)})

    gold = dict(seat_id=row[0]["id"], category="GOLD", accessible=True, aisle_after=True, original=row[0])
    assert edit(gold, dict(seat_id=row[1]["id"], category="INVALID")).status_code == 400
    assert client.get(path, headers=headers).json["items"] == row
    assert edit(gold, dict(seat_id=row[1]["id"], active=False)).status_code == 200
    assert edit(gold).status_code == 409
    start = datetime.now(timezone.utc) + timedelta(days=1)
    body = dict(event_id=event["id"], auditorium_id=room["id"], starts_at=start.isoformat(),
                ends_at=(start+timedelta(hours=2)).isoformat(), booking_closes_at=start.isoformat(),
                booking_opens_at=(start-timedelta(days=2)).isoformat(), price="200.00")
    for prices in ({"GOLD": "0"}, {"GOLD": "2.555"}, {"OTHER": "200"}):
        assert post("shows", dict(body, tier_prices=prices)).status_code == 400
    result = post("shows", dict(body, tier_prices={"GOLD": "375.50"}))
    assert result.status_code == 201 and result.json["seat_count"] == 3
    show = result.json["show"]["id"]
    assert edit(dict(seat_id=row[0]["id"], category="SILVER", accessible=False)).status_code == 200
    seats = client.get(f"/api/v1/shows/{show}/seats").json["items"]
    assert seats[0]["category"] == "GOLD" and seats[0]["accessible"] and seats[0]["aisle_after"]
    assert seats[1]["status"] == "BLOCKED"

    def hold(indices, total):
        return client.post(f"/api/v1/shows/{show}/holds", headers={**headers, "Idempotency-Key": str(total)},
                           json={"show_seat_ids": [seats[i]["show_seat_id"] for i in indices], "expected_total": total})

    assert hold([1], "200").status_code == 409
    assert hold([0, 2], "400").json["error"]["code"] == "PRICE_CHANGED"
    assert hold([0, 2], "575.50").json["total"] == "575.50"
    assert client.patch(f"/api/v1/admin/shows/{show}", headers=headers, json={"price": "99"}).status_code == 409
