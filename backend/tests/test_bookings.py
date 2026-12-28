from datetime import datetime, timedelta, timezone

import pytest
from unittest.mock import Mock

from app.extensions import db
from app.factory import create_app
from app.models import Auditorium, Event, Seat, Show, ShowSeat, Venue
from app.models import Booking, OutboxEvent, SeatHold
from booking_consumer import handle_payment_event


@pytest.fixture
def booking_client():
    app = create_app("testing")
    app.extensions["redis"] = Mock()
    app.extensions["redis"].incr.return_value = 1
    with app.app_context():
        db.create_all()
        venue = Venue(name="Booking Venue", city="Bengaluru", address="1 Main Road")
        auditorium = Auditorium(name="Screen 1", venue=venue)
        seats = [Seat(row_label="A", seat_number=number) for number in range(1, 4)]
        auditorium.seats.extend(seats)
        event = Event(title="Booking Event", description="Test", category="MUSIC", language="English", duration_minutes=120)
        now = datetime.now(timezone.utc)
        show = Show(event=event, auditorium=auditorium, starts_at=now + timedelta(days=1), ends_at=now + timedelta(days=1, minutes=120), booking_opens_at=now - timedelta(minutes=1), booking_closes_at=now + timedelta(days=1))
        show.show_seats = [ShowSeat(seat=seat, price="250.00") for seat in seats]
        db.session.add_all([venue, event, show])
        db.session.commit()
        yield app.test_client()
        db.session.remove()
        db.drop_all()


def register(client, email):
    response = client.post("/api/v1/auth/register", json={"email": email, "full_name": "Customer"})
    assert response.status_code == 202
    action_token = client.application.extensions["test_email_action_tokens"][(email, "SET_PASSWORD")]
    activated = client.post("/api/v1/auth/set-password", json={"token": action_token, "password": "correct horse battery"})
    return activated.get_json()["access_token"]


def create_hold(client, token, seat_id=1):
    return client.post("/api/v1/shows/1/holds", json={"show_seat_ids": [seat_id]}, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"hold-{seat_id}"})


def create_booking(client, token, hold_id):
    return client.post("/api/v1/bookings", json={"hold_id": hold_id}, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"booking-{hold_id}"})


def create_payment(client, token, booking_id):
    return client.post("/api/v1/payments", json={"booking_id": booking_id}, headers={"Authorization": f"Bearer {token}", "Idempotency-Key": f"payment-{booking_id}"})


def test_successful_payment_confirms_booking_and_is_idempotent(booking_client):
    token = register(booking_client, "buyer@example.com")
    hold = create_hold(booking_client, token).get_json()
    booking = create_booking(booking_client, token, hold["hold_id"]).get_json()
    payment = create_payment(booking_client, token, booking["booking_id"]).get_json()

    success = booking_client.post("/api/v1/webhooks/payments", json={"payment_id": payment["payment_id"], "outcome": "SUCCESS", "provider_event_id": "sim-success"})
    duplicate = booking_client.post("/api/v1/webhooks/payments", json={"payment_id": payment["payment_id"], "outcome": "SUCCESS", "provider_event_id": "sim-success"})

    assert success.status_code == 200
    assert success.get_json()["status"] == "SUCCESS"
    assert duplicate.status_code == 200
    assert booking_client.get(f"/api/v1/shows/1/seats").get_json()["items"][0]["status"] == "BOOKED"


def test_payment_saga_confirms_booking_idempotently(booking_client):
    token = register(booking_client, "saga-buyer@example.com")
    hold = create_hold(booking_client, token).get_json()
    booking = create_booking(booking_client, token, hold["hold_id"]).get_json()
    payment = create_payment(booking_client, token, booking["booking_id"]).get_json()
    booking_client.application.config["PAYMENTS_ASYNC"] = True

    accepted = booking_client.post(
        f"/api/v1/payments/{payment['payment_id']}/simulate",
        json={"outcome": "SUCCESS"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert accepted.status_code == 202
    assert booking_client.get(f"/api/v1/bookings/{booking['booking_id']}", headers={"Authorization": f"Bearer {token}"}).get_json()["status"] == "PENDING_PAYMENT"
    with booking_client.application.app_context():
        payment_event = db.session.scalar(db.select(OutboxEvent).where(OutboxEvent.event_type == "PAYMENT_SUCCEEDED"))
        event = {"event_id": payment_event.id, "event_type": payment_event.event_type, "payload": payment_event.payload}

    handle_payment_event(booking_client.application, event)
    handle_payment_event(booking_client.application, event)
    confirmed = booking_client.get(f"/api/v1/bookings/{booking['booking_id']}", headers={"Authorization": f"Bearer {token}"}).get_json()
    assert confirmed["status"] == "CONFIRMED"
    assert booking_client.get("/api/v1/shows/1/seats").get_json()["items"][0]["status"] == "BOOKED"
    with booking_client.application.app_context():
        booking_events = db.session.scalars(db.select(OutboxEvent).where(OutboxEvent.event_type == "BOOKING_CONFIRMED")).all()
        assert len(booking_events) == 1


def test_late_payment_success_requests_refund_without_rebooking(booking_client):
    token = register(booking_client, "saga-late@example.com")
    hold = create_hold(booking_client, token).get_json()
    booking = create_booking(booking_client, token, hold["hold_id"]).get_json()
    payment = create_payment(booking_client, token, booking["booking_id"]).get_json()
    with booking_client.application.app_context():
        db.session.get(SeatHold, hold["hold_id"]).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.session.commit()
    booking_client.application.config["PAYMENTS_ASYNC"] = True
    booking_client.post(
        f"/api/v1/payments/{payment['payment_id']}/simulate",
        json={"outcome": "SUCCESS"},
        headers={"Authorization": f"Bearer {token}"},
    )
    with booking_client.application.app_context():
        payment_event = db.session.scalar(db.select(OutboxEvent).where(OutboxEvent.event_type == "PAYMENT_SUCCEEDED"))
        event = {"event_id": payment_event.id, "event_type": payment_event.event_type, "payload": payment_event.payload}
    handle_payment_event(booking_client.application, event)
    assert booking_client.get(f"/api/v1/bookings/{booking['booking_id']}", headers={"Authorization": f"Bearer {token}"}).get_json()["status"] == "EXPIRED"
    with booking_client.application.app_context():
        refund_event = db.session.scalar(db.select(OutboxEvent).where(OutboxEvent.event_type == "PAYMENT_REFUND_REQUIRED"))
        assert refund_event is not None


def test_failed_payment_does_not_book_seat(booking_client):
    token = register(booking_client, "failed@example.com")
    hold = create_hold(booking_client, token, 2).get_json()
    booking = create_booking(booking_client, token, hold["hold_id"]).get_json()
    payment = create_payment(booking_client, token, booking["booking_id"]).get_json()
    response = booking_client.post(f"/api/v1/payments/{payment['payment_id']}/simulate", json={"outcome": "failed"}, headers={"Authorization": f"Bearer {token}"})

    assert response.get_json()["status"] == "FAILED"
    assert booking_client.get("/api/v1/shows/1/seats").get_json()["items"][1]["status"] == "HELD"


def test_booking_history_and_cancellation_release_inventory(booking_client):
    token = register(booking_client, "cancel@example.com")
    hold = create_hold(booking_client, token, 3).get_json()
    booking = create_booking(booking_client, token, hold["hold_id"]).get_json()
    payment = create_payment(booking_client, token, booking["booking_id"]).get_json()
    booking_client.post(f"/api/v1/payments/{payment['payment_id']}/simulate", json={"outcome": "SUCCESS"}, headers={"Authorization": f"Bearer {token}"})

    history = booking_client.get("/api/v1/bookings", headers={"Authorization": f"Bearer {token}"})
    cancelled = booking_client.post(f"/api/v1/bookings/{booking['booking_id']}/cancel", headers={"Authorization": f"Bearer {token}"})

    assert history.status_code == 200
    assert history.get_json()["items"][0]["status"] == "CONFIRMED"
    assert cancelled.status_code == 200
    assert cancelled.get_json()["status"] == "CANCELLED"
    assert booking_client.get("/api/v1/shows/1/seats").get_json()["items"][2]["status"] == "AVAILABLE"


def test_partial_reclaim(booking_client):
    c = booking_client
    token = register(c, "partial@example.com")
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "pair"}
    pair = c.post("/api/v1/shows/1/holds", json={"show_seat_ids": [1, 2]}, headers=headers)
    db.session.get(SeatHold, pair.json["hold_id"]).expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    db.session.commit()
    assert create_hold(c, token, 1).status_code == 201
    assert create_hold(c, token, 2).status_code == 201


def test_retry_checkout(booking_client):
    c = booking_client
    token = register(c, "retry@example.com")
    hold = create_hold(c, token).json
    b = create_booking(c, token, hold["hold_id"]).json
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "retry"}
    retry = c.post("/api/v1/bookings", json={"hold_id": hold["hold_id"]}, headers=headers)
    assert retry.json["booking_id"] == b["booking_id"]


def test_redelivery(booking_client):
    c = booking_client
    token = register(c, "repeat@example.com")
    b = create_booking(c, token, create_hold(c, token).json["hold_id"]).json
    payment = create_payment(c, token, b["booking_id"]).json
    for i, outcome in enumerate(["SUCCESS", "SUCCESS", "FAILED"]):
        response = c.post("/api/v1/webhooks/payments", json={"payment_id": payment["payment_id"], "outcome": outcome, "provider_event_id": str(i)})
        assert response.status_code == 200
        assert db.session.get(Booking, b["booking_id"]).status == "CONFIRMED"
        assert db.session.get(ShowSeat, 1).status == "BOOKED"


def test_provider_boundary(booking_client):
    c = booking_client
    token = register(c, "provider@example.com")
    b = create_booking(c, token, create_hold(c, token).json["hold_id"]).json
    payment = create_payment(c, token, b["booking_id"]).json
    c.application.config["APP_ENV"] = "production"
    assert c.post(f"/api/v1/payments/{payment['payment_id']}/simulate", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert db.session.get(Booking, b["booking_id"]).status == "PENDING_PAYMENT"


def test_reconcile_stranded_seat(booking_client):
    from scripts.reconcile_inventory import reconcile
    c = booking_client
    token = register(c, "orphan@example.com")
    hold = create_hold(c, token).json
    db.session.get(SeatHold, hold["hold_id"]).status = "EXPIRED"
    db.session.commit()
    reconcile()
    assert db.session.get(ShowSeat, 1).status == "HELD"
    db.session.rollback()
    reconcile(apply=True)
    reconcile(apply=True)
    assert db.session.get(ShowSeat, 1).status == "AVAILABLE"


def test_stale_failure_before_committed_success(booking_client):
    c = booking_client
    token = register(c, "reordered@example.com")
    b = create_booking(c, token, create_hold(c, token).json["hold_id"]).json["booking_id"]
    pid = create_payment(c, token, b).json["payment_id"]
    c.application.config["PAYMENTS_ASYNC"] = True
    assert c.post(f"/api/v1/payments/{pid}/simulate",
                  headers={"Authorization": f"Bearer {token}"}).status_code == 202
    for event_id, outcome in [("stale", "FAILED"), ("success", "SUCCESS"),
                              ("success", "SUCCESS"), ("again", "SUCCESS")]:
        handle_payment_event(c.application, {"event_id": event_id, "payload": {
            "payment_id": pid, "booking_id": b, "outcome": outcome}})
    db.session.expire_all()
    assert db.session.get(Booking, b).status == "CONFIRMED"
    assert db.session.get(ShowSeat, 1).status == "BOOKED"
    assert sorted(db.session.scalars(db.select(OutboxEvent.event_type))) == [
        "BOOKING_CONFIRMED", "PAYMENT_SUCCEEDED"]


def test_commit_failure_does_not_dead_letter_valid_event(monkeypatch):
    import booking_consumer as consumer
    from unittest.mock import MagicMock

    client = MagicMock()
    record = Mock(value={"event_id": "paid"})
    client.__iter__.return_value = iter([record])
    client.commit.side_effect = ConnectionError("group lost")
    producer = Mock()
    process = Mock()
    monkeypatch.setattr(consumer, "KafkaConsumer", Mock(return_value=client))
    monkeypatch.setattr(consumer, "KafkaProducer", Mock(return_value=producer))
    monkeypatch.setattr(consumer, "handle_payment_event", process)
    app = Mock(config={"PAYMENT_EVENTS_TOPIC": "test", "KAFKA_BOOTSTRAP_SERVERS": "test"})
    with pytest.raises(ConnectionError):
        consumer.consume(app)
    process.assert_called_once_with(app, record.value)
    producer.send.assert_not_called()
    client.close.assert_called_once()


def cancelled_payment(c):
    from app.models import Payment
    token = register(c, "return@example.com")
    b = create_booking(c, token, create_hold(c, token).json["hold_id"]).json["booking_id"]
    pid = create_payment(c, token, b).json["payment_id"]
    headers = {"Authorization": f"Bearer {token}"}
    assert c.post(f"/api/v1/payments/{pid}/simulate", headers=headers).status_code == 200
    result = c.post(f"/api/v1/bookings/{b}/cancel", headers=headers)
    assert result.json["refunds"][0]["status"] == "REFUND_REQUIRED"
    assert c.post(f"/api/v1/bookings/{b}/cancel", headers=headers).status_code == 422
    return db.session.get(Payment, pid), headers


def test_refund_round_trip(booking_client):
    from app.tasks.refunds import process_one
    payment, headers = cancelled_payment(booking_client)
    pid, bid = payment.id, payment.booking_id
    db.session.commit()
    assert process_one()
    assert payment.status == "REFUND_PROCESSING"
    payment.refund_due_at = datetime.now(timezone.utc)
    db.session.commit()
    assert process_one()
    assert not process_one()
    assert payment.status == "REFUNDED"
    assert booking_client.post(f"/api/v1/payments/{pid}/simulate", headers=headers).json["duplicate"]
    result = booking_client.get(f"/api/v1/bookings/{bid}", headers=headers).json
    assert result["status"] == "CANCELLED"
    assert result["refunds"][0]["reference"] == f"sim-{pid}"
    assert db.session.query(OutboxEvent).filter_by(event_type="REFUNDED").count() == 1


@pytest.mark.parametrize("outcome,expected", [("failed", "REFUND_FAILED"), ("review", "REFUND_REVIEW")])
def test_refund_terminal_errors(booking_client, monkeypatch, outcome, expected):
    from app.tasks import refunds
    payment, _ = cancelled_payment(booking_client)
    db.session.commit()
    monkeypatch.setattr(refunds, "provider_result", lambda job: (outcome, None))
    assert refunds.process_one()
    assert not refunds.process_one()
    assert payment.status == expected
    assert payment.refund_due_at is None


def test_timeout_retries_same_refund(booking_client, monkeypatch):
    from app.tasks import refunds
    payment, _ = cancelled_payment(booking_client)
    payment.provider = "RAZORPAY"
    payment.provider_order_id = "order_1"
    payment.provider_payment_id = "pay_1"
    db.session.commit()
    booking_client.application.config.update(PAYMENT_PROVIDER="RAZORPAY", RAZORPAY_KEY_ID="test", RAZORPAY_KEY_SECRET="secret",
                                             RAZORPAY_REFUNDS_ENABLED=True)
    source = dict(id="pay_1", order_id="order_1", amount=25000, currency="INR", status="captured")
    result = dict(id="rfnd_1", payment_id="pay_1", amount=25000, currency="INR",
                  receipt=payment.id, status="processed")
    def response(data):
        return Mock(status_code=200, json=lambda: data)
    call = Mock(side_effect=[response(source), refunds.requests.Timeout(), response(source), response(result)])
    monkeypatch.setattr(refunds.requests, "request", call)
    db.session.commit()
    assert refunds.process_one()
    assert payment.status == "REFUND_INITIATED"
    payment.refund_due_at = datetime.now(timezone.utc)
    db.session.commit()
    assert refunds.process_one()
    assert call.call_args_list[1] == call.call_args_list[3]
    assert call.call_args_list[1].kwargs["headers"]["X-Refund-Idempotency"] == payment.id
    assert payment.status == "REFUNDED"


def test_refund_webhook_only_wakes_verified_lookup(booking_client, monkeypatch):
    import hashlib
    import hmac
    import json
    from app.tasks import refunds
    c = booking_client
    payment, _ = cancelled_payment(c)
    payment.provider = "RAZORPAY"
    payment.provider_order_id = "order_1"
    payment.provider_payment_id = "pay_1"
    payment.provider_refund_id = "rfnd_1"
    payment.status = "REFUND_PROCESSING"
    payment.refund_due_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    db.session.commit()
    c.application.config.update(PAYMENT_PROVIDER="RAZORPAY", RAZORPAY_KEY_ID="test", RAZORPAY_KEY_SECRET="secret",
                                RAZORPAY_WEBHOOK_SECRET="hook", RAZORPAY_REFUNDS_ENABLED=True)
    result = dict(id="rfnd_1", payment_id="pay_1", amount=25000, currency="INR",
                  receipt=payment.id, status="processed")
    body = json.dumps({"event": "refund.processed", "payload": {"refund": {"entity": result}}}).encode()
    hook = "/api/v1/webhooks/razorpay"
    assert c.post(hook, data=body).status_code == 400
    signature = hmac.new(b"hook", body, hashlib.sha256).hexdigest()
    assert c.post(hook, data=body, headers={"X-Razorpay-Signature": signature}).status_code == 200
    assert payment.status == "REFUND_PROCESSING"
    db.session.commit()
    request = Mock(return_value=Mock(status_code=200, json=lambda: result))
    monkeypatch.setattr(refunds.requests, "request", request)
    assert refunds.process_one()
    assert request.call_args.args == ("GET", "https://api.razorpay.com/v1/refunds/rfnd_1")
    assert payment.status == "REFUNDED"


def test_existing_refund_recovered_without_second_post(booking_client, monkeypatch):
    from app.tasks import refunds
    cfg = booking_client.application.config
    cfg.update(PAYMENT_PROVIDER="RAZORPAY", RAZORPAY_KEY_ID="test", RAZORPAY_KEY_SECRET="secret",
               RAZORPAY_REFUNDS_ENABLED=True)
    job = refunds.RefundJob("payment-123", "RAZORPAY", "pay_1", "order_1", 25000, "INR", None, 2)
    charge = dict(id="pay_1", order_id="order_1", amount=25000, currency="INR", status="refunded")
    result = dict(id="rfnd_1", payment_id="pay_1", amount=25000, currency="INR",
                  receipt=job.payment_id, status="processed")
    request = Mock(side_effect=[Mock(status_code=200, json=lambda: charge),
                                Mock(status_code=200, json=lambda: {"items": [result]})])
    monkeypatch.setattr(refunds.requests, "request", request)
    assert refunds.provider_result(job) == ("processed", "rfnd_1")
    assert [call.args[0] for call in request.call_args_list] == ["GET", "GET"]
    cfg["RAZORPAY_REFUNDS_ENABLED"] = False
    assert refunds.provider_result(job) == ("review", None)
    assert request.call_count == 2

def ticket_setup(client):
    from app.models import User
    from app.models.catalogue import Assignment
    token = register(client, "customer@example.com")
    staff = register(client, "staff@example.com")
    user = db.session.scalar(db.select(User).where(User.email == "staff@example.com"))
    user.role = "VENUE_ADMIN"
    db.session.add(Assignment(user_id=user.id, venue_id=1))
    db.session.commit()
    customer = {"Authorization": f"Bearer {token}"}
    headers = {"Authorization": f"Bearer {staff}"}
    hold = client.post("/api/v1/shows/1/holds", json={"show_seat_ids": [1, 2]},
                       headers={**customer, "Idempotency-Key": "two-seats"}).get_json()
    booking = create_booking(client, token, hold["hold_id"]).get_json()
    assert not booking["items"][0]["ticket_code"]
    payment = create_payment(client, token, booking["booking_id"]).get_json()
    assert client.post("/api/v1/webhooks/payments", json={"payment_id": payment["payment_id"],
        "outcome": "SUCCESS", "provider_event_id": "issue-tickets"}).status_code == 200
    url = "/api/v1/bookings/" + booking["booking_id"]
    details = client.get(url, headers=customer)
    assert details.headers["Cache-Control"] == "private, no-store"
    assert client.get(url, headers=headers).status_code == 404
    codes = [item["ticket_code"] for item in details.get_json()["items"]]
    assert codes[0] and codes[1] and codes[0] != codes[1]
    return customer, headers, url, codes


def test_venue_tickets(booking_client):
    from app.models.catalogue import Assignment, Audit
    client = booking_client
    customer, staff, url, codes = ticket_setup(client)
    gate = "/api/v1/admin/check-in/1"

    def scan(code, auth=staff):
        return client.post(gate, headers=auth, json={"code": code})

    assert scan(codes[0], customer).status_code == 403
    assert scan("bad").status_code == 400
    assert scan("a" * 32).status_code == 404
    assert scan(codes[0]).status_code == 409
    show = db.session.get(Show, 1)
    show.starts_at = datetime.now(timezone.utc) + timedelta(minutes=30)
    db.session.commit()
    assert scan(codes[0]).status_code == 200
    assert scan(codes[0]).status_code == 409
    assert client.post(url + "/cancel", headers=customer).status_code == 409
    stats = client.get(gate, headers=staff).get_json()
    assert stats["admitted"] == 1 and stats["total"] == 2
    assert len(stats["recent"]) == 1 and codes[0] not in str(stats)
    assert db.session.scalar(db.select(Audit)).action == "ticket.admit"
    show.ends_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    show.starts_at = show.ends_at - timedelta(hours=1)
    db.session.commit()
    assert "expired" in scan(codes[1]).get_json()["error"]["message"]
    db.session.query(Assignment).delete()
    db.session.commit()
    assert scan(codes[1]).status_code == 403


def test_cancel_revokes_codes(booking_client):
    customer, staff, url, codes = ticket_setup(booking_client)
    cancelled = booking_client.post(url + "/cancel", headers=customer).get_json()
    assert not any(i["ticket_code"] for i in cancelled["items"])
    response = booking_client.post("/api/v1/admin/check-in/1", headers=staff, json={"code": codes[1]})
    assert "no longer valid" in response.get_json()["error"]["message"]


def test_concurrent_admission(booking_client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    if db.engine.dialect.name != "postgresql":
        pytest.skip("Requires row locks")
    _, staff, _, codes = ticket_setup(booking_client)
    show = db.session.get(Show, 1)
    show.starts_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    db.session.commit()
    barrier = Barrier(2)
    def scan(_):
        client = booking_client.application.test_client()
        barrier.wait(timeout=10)
        return client.post("/api/v1/admin/check-in/1", headers=staff, json={"code": codes[0]}).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(scan, range(2))) == [200, 409]


def test_refunded_ticket_and_other_venue_rejected(booking_client):
    from app.models import Payment
    from app.models.catalogue import Assignment
    customer, staff, url, codes = ticket_setup(booking_client)
    gate = "/api/v1/admin/check-in/1"
    payment = db.session.scalar(db.select(Payment))
    payment.status = "REFUNDED"
    db.session.commit()
    assert not booking_client.get(url, headers=customer).get_json()["items"][0]["ticket_code"]
    assert booking_client.post(gate, headers=staff, json={"code": codes[0]}).status_code == 409
    venue = Venue(name="Other", city="Chennai", address="Road")
    db.session.add(venue)
    db.session.flush()
    db.session.scalar(db.select(Assignment)).venue_id = venue.id
    db.session.commit()
    assert booking_client.get(gate, headers=staff).status_code == 404
    assert booking_client.post(gate, headers=staff, json={"code": codes[0]}).status_code == 404


@pytest.fixture
def razor_order(booking_client, monkeypatch):
    from app.models import Payment
    from app.bookings import provider, routes
    client = booking_client
    client.application.config.update(PAYMENT_PROVIDER="RAZORPAY", RAZORPAY_KEY_ID="rzp_test_example",
                                     RAZORPAY_KEY_SECRET="sandbox-secret", RAZORPAY_WEBHOOK_SECRET="hook")
    token = register(client, "checkout@example.com")
    hold = create_hold(client, token).json
    booking = create_booking(client, token, hold["hold_id"]).json
    create = Mock(return_value=dict(id="order_1", amount=25000, currency="INR", receipt=booking["booking_reference"]))
    monkeypatch.setattr(routes, "razorpay", create)
    payment = create_payment(client, token, booking["booking_id"])
    assert payment.status_code == 201
    pid = payment.json["payment_id"]
    lookup = Mock(return_value=dict(count=0, items=[]))
    monkeypatch.setattr(provider, "razorpay", lookup)
    assert create_payment(client, token, booking["booking_id"]).json["payment_id"] == pid
    assert create.call_count == 1
    assert db.session.get(Payment, pid).gateway_mode == "TEST"
    return client, token, pid, booking["booking_id"], lookup


def attempt(**changes):
    return dict(dict(id="pay_1", order_id="order_1", currency="INR", amount=25000,
                     status="captured", captured=True), **changes)


def test_checkout_requires_capture_and_reuses_order(razor_order):
    import hmac
    from app.models import Payment
    c, token, pid, bid, lookup = razor_order
    headers = {"Authorization": "Bearer " + token}
    path = f"/api/v1/payments/{pid}/verify"
    data = dict(razorpay_order_id="order_1", razorpay_payment_id="pay_1", razorpay_signature="invalid")
    assert c.post(path, headers=headers, json=data).status_code == 400
    data["razorpay_signature"] = hmac.digest(b"sandbox-secret", b"order_1|pay_1", "sha256").hex()
    lookup.return_value = dict(count=1, items=[attempt(status="authorized", captured=False)])
    assert c.post(path, headers=headers, json=data).status_code == 202
    assert db.session.get(Booking, bid).status == "PENDING_PAYMENT"
    assert create_payment(c, token, bid).json["status"] == "PROCESSING"
    lookup.return_value = dict(count=1, items=[attempt()])
    for _ in range(2):
        assert c.post(path, headers=headers, json=data).status_code == 200
    assert db.session.get(Payment, pid).provider_payment_id == "pay_1"
    assert db.session.get(Booking, bid).status == "CONFIRMED"
    assert db.session.query(OutboxEvent).filter_by(event_type="BOOKING_CONFIRMED").count() == 1


@pytest.mark.parametrize("items,issue", [
    ([attempt(amount=10)], "PAYMENT_MISMATCH"),
    ([attempt(currency="USD")], "PAYMENT_MISMATCH"),
    ([attempt(order_id="order_2")], "PAYMENT_MISMATCH"),
    ([attempt(), attempt(id="pay_2")], "MULTIPLE_CAPTURES"),
    ([attempt(amount_refunded=25000)], "EXTERNAL_REFUND"),
])
def test_provider_alerts(razor_order, items, issue):
    from app.models import User
    from app.bookings.provider import reconcile
    c, token, pid, bid, lookup = razor_order
    lookup.return_value = dict(count=len(items), items=items)
    assert reconcile(pid) == issue
    assert db.session.get(Booking, bid).status == "PENDING_PAYMENT"
    headers = {"Authorization": "Bearer " + token}
    endpoint = "/api/v1/admin/finance"
    assert c.get(endpoint, headers=headers).status_code == 403
    db.session.scalar(db.select(User)).role = "SUPER_ADMIN"
    db.session.commit()
    summary = c.get(endpoint, headers=headers).json
    assert summary["alerts"][0]["issue"] == issue
    assert summary["groups"]["TEST"]["pending"] == "250.00"
    assert c.get(endpoint+"?venue_id=9999", headers=headers).json["alerts"] == []


def test_recovery_after_failed_attempt_and_worker_lease(razor_order):
    from app.tasks.reconcile import claim
    from app.bookings.provider import reconcile
    from app.models import Payment
    c, token, pid, bid, lookup = razor_order
    lookup.return_value = dict(count=1, items=[attempt(status="failed", captured=False)])
    assert create_payment(c, token, bid).json["provider_order_id"] == "order_1"
    p = db.session.get(Payment, pid)
    p.check_due_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.session.commit()
    assert claim() == pid and claim() is None
    lookup.return_value = dict(count=2, items=[attempt(status="failed", captured=False), attempt(id="pay_2")])
    assert reconcile(pid) == "CAPTURED"
    assert db.session.get(Booking, bid).status == "CONFIRMED"


def test_late_capture_and_unavailable_lookup(razor_order):
    from app.tasks.reconcile import close_expired
    from app.bookings.provider import reconcile
    from app.models import Payment
    import requests
    c, token, pid, bid, lookup = razor_order
    lookup.side_effect = requests.Timeout()
    assert reconcile(pid) == "LOOKUP_FAILED"
    assert db.session.get(Payment, pid).check_due_at
    db.session.scalar(db.select(SeatHold)).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.session.commit()
    close_expired()
    assert db.session.get(Booking, bid).status == "EXPIRED"
    lookup.side_effect = None
    lookup.return_value = dict(count=1, items=[attempt()])
    assert reconcile(pid) == "CAPTURED"
    assert db.session.get(Payment, pid).status == "REFUND_REQUIRED"
    assert db.session.get(Booking, bid).status == "EXPIRED"

def test_analytics_scope_modes_costs_and_heat(booking_client):
    from app.models import User
    from app.models.catalogue import Assignment, Audit
    client = booking_client
    customer, staff, url, codes = ticket_setup(client)
    report = "/api/v1/admin/analytics"
    assert client.get(report, headers=customer).status_code == 403
    assert client.get(report+"?venue_id=42", headers=staff).status_code == 404
    assert client.get(report+"?from=2026-10-11&to=2026-01-01", headers=staff).status_code == 400
    assert client.get(report+"?mode=LIVE", headers=staff).json["metrics"]["orders"] == 0
    result = client.get(report+"?mode=AUTO", headers=staff).json
    assert result["mode"] == "SIMULATED"
    assert result["metrics"]["orders"] == 1 and result["metrics"]["new"] == 1
    assert result["metrics"]["net"] == "500.00"
    assert result["tiers"][0]["orders"] == 2
    assert sum(result["hours"]) == 1
    cost = report + "/shows/1/cost"
    assert client.patch(cost, headers=customer, json={"cost":"22"}).status_code == 403
    assert client.patch(cost, headers=staff, json={"cost":"-10"}).status_code == 400
    assert client.patch(cost, headers=staff, json={"cost":"120.75"}).status_code == 200
    assert db.session.scalar(db.select(Audit)).action == "show.cost"
    start = datetime.now(timezone.utc).date()-timedelta(days=1)
    span = f"?from={start}&to={start+timedelta(days=4)}&mode=SIMULATED&grain=week"
    result = client.get(report+span, headers=staff).json
    show = result["shows"][0]
    assert show["profit"] == "379.25" and show["unsold"] == 1 and show["occupancy"] == 66.7
    assert result["screens"][0]["hours"] == 2
    assert sum(c["sold"] for c in result["heat"]) == 2
    assert client.post(url + "/cancel", headers=customer).status_code == 200
    result = client.get(report+span, headers=staff).json
    assert result["metrics"]["cancellation_rate"] == 100
    assert result["metrics"]["refund_rate"] == 0
    from app.models import Payment
    db.session.scalar(db.select(Payment)).status = "REFUNDED"
    db.session.commit()
    result = client.get(report+span, headers=staff).json
    assert result["metrics"]["refund_rate"] == 100
    assert result["metrics"]["net"] == "0.00"
    assert result["venues"][0]["refunded"] == "500.00"
    assert result["shows"][0]["profit"] == "-120.75"
    venue = Venue(name="Unrelated", city="Delhi", address="Road")
    db.session.add(venue)
    db.session.flush()
    db.session.scalar(db.select(Assignment)).venue_id = venue.id
    db.session.commit()
    assert client.patch(cost, headers=staff, json={"cost":None}).status_code == 404
    result = client.get(report+span, headers=staff).json
    assert not result["shows"] and not result["venues"] and not result["heat"]
    assert result["metrics"]["orders"] == 0


def test_analytics_comparison_and_repeat_rate(booking_client):
    from app.models import Payment
    c = booking_client
    customer, staff, _, _ = ticket_setup(c)
    token = customer["Authorization"].split()[1]
    next_hold = create_hold(c, token, 3).json
    booking = create_booking(c, token, next_hold["hold_id"]).json
    payment = create_payment(c, token, booking["booking_id"]).json
    response = c.post("/api/v1/webhooks/payments", json={"payment_id": payment["payment_id"],
        "outcome": "SUCCESS", "provider_event_id": "second-checkout"})
    assert response.status_code == 200
    endpoint = "/api/v1/admin/analytics?mode=SIMULATED&grain=month"
    result = c.get(endpoint, headers=staff).json
    assert result["metrics"]["average"] == "375.00"
    assert result["metrics"]["new"] == 1 and result["metrics"]["repeat_rate"] == 100
    old = db.session.scalar(db.select(Payment).where(Payment.id != payment["payment_id"]))
    old.created_at = datetime.now(timezone.utc) - timedelta(days=33)
    db.session.commit()
    result = c.get(endpoint, headers=staff).json
    assert result["metrics"]["new"] == 0 and result["metrics"]["returning"] == 1
    assert result["metrics"]["orders"] == result["comparison"]["orders"] == 1
    assert result["comparison"]["new"] == 1 and result["comparison"]["net"] == "500.00"
    assert result["metrics"]["net"] == "250.00"
    assert sum(t["orders"] for t in result["timeline"]) == 1
    assert not any("buyer" in t for t in result["timeline"])


def offer_setup(client):
    from app.models import User
    from app.models.catalogue import Assignment
    token = register(client, "offers@example.com")
    user = db.session.scalar(db.select(User).where(User.email == "offers@example.com"))
    user.role = "VENUE_ADMIN"
    db.session.add(Assignment(user_id=user.id, venue_id=1))
    db.session.commit()
    staff = {"Authorization": f"Bearer {token}"}
    campaign = dict(code="WELCOME", kind="PERCENT", value="12.35", minimum="500",
                    max_uses=1, venue_id=1, event_id=1, first_only=True,
                    expires_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
    return staff, campaign


def test_promotion_payment_and_reporting(booking_client):
    c = booking_client
    staff, campaign = offer_setup(c)
    url = "/api/v1/admin/promotions"
    token = register(c, "buyer@example.com")
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": "offer"}
    assert c.post(url, headers=headers, json=campaign).status_code == 403
    assert c.post(url, headers=staff, json=dict(campaign, venue_id=2)).status_code == 404
    assert c.post(url, headers=staff, json=campaign).status_code == 201
    hold = c.post("/api/v1/shows/1/holds", json={"show_seat_ids": [1, 2]}, headers=headers).json
    body = dict(hold_id=hold["hold_id"], coupon="welcome", amount="1")
    def order(path="", **changes):
        return c.post("/api/v1/bookings" + path, headers=headers, json=dict(body, **changes))
    assert order("/quote").json["amount"] == "438.25"
    assert c.get(url, headers=staff).json["items"][0]["used"] == 0
    booking = order().json
    assert sorted(i["unit_price"] for i in booking["items"]) == ["219.12", "219.13"]
    assert order().json["booking_id"] == booking["booking_id"]
    assert order(coupon="").status_code == 409
    assert c.get("/api/v1/holds/" + hold["hold_id"], headers=headers).json["quote"]["locked"]
    payment = create_payment(c, token, booking["booking_id"]).json
    assert payment["amount"] == "438.25"
    assert c.post("/api/v1/webhooks/payments", json={"payment_id": payment["payment_id"],
        "outcome": "SUCCESS", "provider_event_id": "promo-success"}).status_code == 200
    item = c.get(url, headers=staff).json["items"][0]
    assert item["used"] == 1
    assert item["sales"] == [dict(mode="SIMULATED", orders=1, savings="61.75", net="438.25")]
    second = create_hold(c, token, 3).json["hold_id"]
    assert c.post(url, headers=staff, json=dict(campaign, code="NEW", minimum=0)).status_code == 201
    assert "first booking" in order("/quote", hold_id=second, coupon="NEW").json["error"]["message"]


def test_offer_limits_and_pause(booking_client):
    c = booking_client
    staff, campaign = offer_setup(c)
    url = "/api/v1/admin/promotions"
    campaign.update(kind="FIXED", value="50", minimum="250", first_only=False)
    assert c.post(url, headers=staff, json=dict(campaign, expires_at="2020-01-01T00:00:00Z")).status_code == 400
    uid = c.post(url, headers=staff, json=campaign).json["id"]
    def attempt(token, hold):
        return c.post("/api/v1/bookings", headers={"Authorization": f"Bearer {token}",
            "Idempotency-Key": hold}, json=dict(hold_id=hold, coupon="WELCOME"))
    first = register(c, "one@example.com")
    second = register(c, "two@example.com")
    a = create_hold(c, first, 1).json["hold_id"]
    b = create_hold(c, second, 2).json["hold_id"]
    for active in (False, True):
        assert c.patch(f"{url}/{uid}", headers=staff, json=dict(active=active)).status_code == 200
        if not active:
            assert attempt(first, a).status_code == 422
    assert attempt(first, a).json["amount"] == "200.00"
    assert attempt(second, b).status_code == 422
    db.session.get(SeatHold, a).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.session.commit()
    assert attempt(second, b).status_code == 201


def test_private_customer_feed_and_discovery(booking_client):
    c = booking_client
    staff, campaign = offer_setup(c)
    url = "/api/v1/me"
    buyer = {"Authorization": "Bearer " + register(c, "fan@example.com")}
    assert c.get(url + "/feed").status_code == 401
    assert c.put(url + "/saved/1", headers=buyer).status_code == 200
    assert c.put(url + "/saved/1", headers=buyer).status_code == 200
    assert c.put(url + "/saved/999", headers=buyer).status_code == 404
    def feed(auth=buyer):
        return c.get(url + "/feed", headers=auth).json
    assert [e["id"] for e in feed()["saved"]] == [1]
    assert not feed()["picks"] and not feed(staff)["saved"]
    assert feed(staff)["picks"][0]["id"] == 1
    create = "/api/v1/admin/promotions"
    assert c.post(create, headers=staff, json=campaign).status_code == 201
    assert not feed()["offers"]
    campaign.update(code="PUBLIC", discoverable=True)
    offer = c.post(create, headers=staff, json=campaign).json
    assert [o["code"] for o in feed()["offers"]] == ["PUBLIC"]
    assert not feed()["notices"]
    assert c.patch(url + "/inbox", headers=buyer, json={"reminders": "false"}).status_code == 400
    assert c.patch(url + "/inbox", headers=buyer, json={"offer_alerts": True}).status_code == 200
    notice = feed()["notices"][0]
    assert not notice["read"]
    assert c.patch(url + "/inbox", headers=buyer, json={"seen": [notice["key"]]}).status_code == 200
    assert feed()["notices"][0]["read"] and not feed(staff)["notices"]
    assert c.patch(create + "/" + str(offer["id"]), headers=staff, json={"active": False}).status_code == 200
    assert not feed()["offers"]
    assert c.delete(url + "/saved/1", headers=buyer).status_code == 200
    assert not feed()["saved"]
    c.patch(url + "/inbox", headers=buyer, json={"recommendations": False})
    assert not feed()["picks"]


def test_reminders_follow_confirmations_and_cancellations(booking_client):
    c = booking_client
    token = register(c, "soon@example.com")
    headers = {"Authorization": "Bearer " + token}
    hold = create_hold(c, token).json
    booking = create_booking(c, token, hold["hold_id"]).json
    pay = create_payment(c, token, booking["booking_id"]).json
    def labels():
        return [n["label"] for n in c.get("/api/v1/me/feed", headers=headers).json["notices"]]
    assert not labels()
    assert c.post("/api/v1/webhooks/payments", json={"payment_id": pay["payment_id"],
        "outcome": "SUCCESS", "provider_event_id": "reminder-success"}).status_code == 200
    assert labels() == ["Starting soon", "Booking confirmed"]
    c.patch("/api/v1/me/inbox", headers=headers, json={"reminders": False})
    assert labels() == ["Booking confirmed"]
    c.patch("/api/v1/me/inbox", headers=headers, json={"reminders": True})
    c.post("/api/v1/bookings/" + booking["booking_id"] + "/cancel", headers=headers)
    assert labels() == ["Booking cancelled"]


def test_overdue_jobs_metric(booking_client):
    token = register(booking_client, "backlog@example.com")
    hold = create_hold(booking_client, token).json
    booking = create_booking(booking_client, token, hold["hold_id"]).json
    payment = create_payment(booking_client, token, booking["booking_id"]).json
    from app.models import Payment
    row = db.session.get(Payment, payment["payment_id"])
    row.provider = "RAZORPAY"
    row.check_due_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.session.commit()
    booking_client.application.config["APP_ENV"] = "production"
    metrics = booking_client.get("/metrics").text
    assert 'ticket_booking_overdue_jobs{queue="reconciliation"} 1.0' in metrics
    assert "ticket_booking_backlog_sample_ok 1.0" in metrics
    assert payment["payment_id"] not in metrics
    row.status = "REFUND_PROCESSING"
    row.refund_due_at = row.check_due_at
    db.session.commit()
    metrics = booking_client.get("/metrics").text
    assert 'ticket_booking_overdue_jobs{queue="refunds"} 1.0' in metrics
    assert 'ticket_booking_overdue_jobs{queue="reconciliation"} 0.0' in metrics
