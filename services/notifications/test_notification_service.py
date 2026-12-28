import importlib.util
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("notification_service.py")
SPEC = importlib.util.spec_from_file_location("notification_service", MODULE_PATH)
notification_service = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(notification_service)


def test_confirmation_email_contains_reference_and_amount():
    subject, plain, html = notification_service.render_email({
        "event_type": "BOOKING_CONFIRMED",
        "payload": {
            "booking_id": "booking-id",
            "booking_reference": "BK-123",
            "show_id": 9,
            "amount": "500.00",
            "currency": "INR",
        },
    })
    assert subject == "Booking confirmed: BK-123"
    assert "BK-123" in plain
    assert "INR 500.00" in plain
    assert "Show ID: 9" in plain
    assert "BK-123" in html
    assert "/bookings/booking-id" in plain and "/bookings/booking-id" in html


def test_cancellation_email_has_cancellation_subject():
    subject, plain, _ = notification_service.render_email({
        "event_type": "BOOKING_CANCELLED",
        "payload": {"booking_id": "booking-id", "booking_reference": "BK-456"},
    })
    assert subject == "Booking cancelled: BK-456"
    assert "cancelled" in plain


def test_internal_transactional_email_requires_service_token(monkeypatch):
    sent = []
    monkeypatch.setattr(notification_service, "INTERNAL_SERVICE_TOKEN", "test-internal-token")
    monkeypatch.setattr(notification_service, "send_email", lambda *args: sent.append(args))
    client = notification_service.create_app().test_client()
    payload = {"recipient": "person@example.com", "subject": "Set password", "text": "Open link", "html": "<p>Open link</p>"}

    denied = client.post("/internal/send-email", json=payload)
    assert denied.status_code == 401
    response = client.post("/internal/send-email", json=payload, headers={"X-Internal-Service-Token": "test-internal-token"})

    assert response.status_code == 202
    assert sent == [("person@example.com", "Set password", "Open link", "<p>Open link</p>")]


def test_refund_messages_distinguish_review_and_completion():
    payload = {"booking_id": "b", "booking_reference": "BK-1", "amount": "250.00", "simulated": True}
    for event_type in ("REFUNDED", "REFUND_FAILED", "REFUND_REVIEW"):
        subject, plain, html = notification_service.render_email({"event_type": event_type, "payload": payload})
        assert "BK-1" in subject and "INR 250.00" in plain
        assert "No money moved" in html
        assert ("Contact support" in plain) == (event_type != "REFUNDED")
