"""Serve a disposable localhost checkout against the configured Razorpay Test account."""
import os
import secrets
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

def main():
    os.environ["TEST_DATABASE_URL"] = "sqlite:///:memory:"
    from app.factory import create_app
    from app.extensions import db
    from app.models import User, Event, Venue, Auditorium, Seat, Show, ShowSeat
    from app.auth.routes import hash_password
    app = create_app("testing")
    if not app.config["RAZORPAY_KEY_ID"].startswith("rzp_test_") or not app.config["RAZORPAY_KEY_SECRET"]:
        raise SystemExit("Requires Razorpay test credentials")
    password = os.environ.get("SANDBOX_PASSWORD")
    if not password:
        raise SystemExit("Set a disposable SANDBOX_PASSWORD")
    app.config.update(PAYMENT_PROVIDER="RAZORPAY", PAYMENT_SERVICE_URL="", BOOKING_SERVICE_URL="",
                      CATALOG_SERVICE_URL="", JWT_SECRET_KEY=secrets.token_hex(32), RAZORPAY_REFUNDS_ENABLED=False,
                      RAZORPAY_WEBHOOK_SECRET="", NOTIFICATION_SERVICE_URL="")
    app.extensions["redis"] = Mock()
    app.extensions["redis"].incr.return_value = 1
    with app.app_context():
        if db.engine.url.database != ":memory:":
            raise SystemExit("Requires in-memory database")
        db.create_all()
        user = User(full_name="Sandbox", email="sandbox@example.com", password_hash=hash_password(password))
        venue = Venue(name="Sandbox", city="Delhi", address="Test")
        room = Auditorium(name="Test", venue=venue)
        seat = Seat(row_label="A", seat_number=1, auditorium=room)
        event = Event(title="Sandbox checkout", description="Test mode only", category="TALK",
                      language="English", duration_minutes=60)
        now = datetime.now(timezone.utc)
        show = Show(event=event, auditorium=room, starts_at=now+timedelta(hours=1),
                    ends_at=now+timedelta(hours=2), booking_opens_at=now-timedelta(hours=1),
                    booking_closes_at=now+timedelta(minutes=55))
        show.show_seats = [ShowSeat(seat=seat, price="10.00")]
        db.session.add_all([user,show])
        db.session.commit()
    app.run(host="127.0.0.1", port=15156, debug=False, use_reloader=False, threaded=False)


if __name__ == "__main__":
    main()
