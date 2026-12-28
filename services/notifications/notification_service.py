"""Kafka consumer that delivers booking lifecycle emails."""

from __future__ import annotations

from datetime import datetime, timezone
from email.message import EmailMessage
from html import escape
import hmac
import json
import logging
import os
import smtplib
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Flask, jsonify, request
from kafka import KafkaConsumer, KafkaProducer
import psycopg
from psycopg.conninfo import conninfo_to_dict


logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("notification-service")

DATABASE_URL = os.getenv("NOTIFICATION_DATABASE_URL", "postgresql://localhost/ticket_booking")
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092").split(",")
BOOKING_EVENTS_TOPIC = os.getenv("BOOKING_EVENTS_TOPIC", "booking.events.v1")
NOTIFICATION_GROUP_ID = os.getenv("NOTIFICATION_GROUP_ID", "notification-service")
AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://127.0.0.1:5000").rstrip("/")
INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "")
EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "smtp").lower()
EMAIL_FROM = os.getenv("EMAIL_FROM", "tickets@example.local")
MAX_DELIVERY_ATTEMPTS = int(os.getenv("MAX_DELIVERY_ATTEMPTS", "3"))

SUPPORTED_EVENTS = {"BOOKING_CONFIRMED", "BOOKING_CANCELLED", "REFUNDED", "REFUND_FAILED", "REFUND_REVIEW"}


def connect_db():
    """Open a short-lived connection to this service's owned schema."""
    conninfo = conninfo_to_dict(DATABASE_URL)
    conninfo.pop("schema", None)
    return psycopg.connect(**conninfo)


def initialize_schema() -> None:
    with connect_db() as connection:
        connection.execute("CREATE SCHEMA IF NOT EXISTS notification_service")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notification_service.deliveries (
                event_id VARCHAR(36) PRIMARY KEY,
                event_type VARCHAR(100) NOT NULL,
                booking_id VARCHAR(36) NOT NULL,
                user_id BIGINT NOT NULL,
                status VARCHAR(20) NOT NULL,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                sent_at TIMESTAMPTZ
            )
            """
        )


def resolve_recipient(user_id: int) -> tuple[str, str]:
    if not INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN must be configured")
    request = Request(
        f"{AUTH_SERVICE_URL}/api/v1/internal/users/{user_id}/email",
        headers={"X-Internal-Service-Token": INTERNAL_SERVICE_TOKEN},
    )
    try:
        with urlopen(request, timeout=3) as response:
            body = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"Auth service recipient lookup failed: {exc}") from exc
    return body["email"], body.get("full_name", "Customer")


def render_email(event: dict) -> tuple[str, str, str]:
    event_type = event["event_type"]
    payload = event["payload"]
    reference = payload.get("booking_reference", payload["booking_id"])
    amount = payload.get("amount", "")
    currency = payload.get("currency", "INR")
    if event_type == "BOOKING_CONFIRMED":
        subject = f"Booking confirmed: {reference}"
        status = "confirmed"
        action = "Your booking is confirmed. Keep this reference for your records."
    elif event_type == "REFUNDED":
        status = "refund processed"
        subject = f"Refund processed: {reference}"
        action = "Your refund was processed. Bank posting times can vary."
    elif event_type in {"REFUND_FAILED", "REFUND_REVIEW"}:
        status = "refund failed" if event_type == "REFUND_FAILED" else "refund needs review"
        subject = f"Refund update: {reference}"
        action = "Your refund could not be confirmed. Contact support with your booking reference."
    else:
        subject = f"Booking cancelled: {reference}"
        status = "cancelled"
        action = "Your booking has been cancelled."
    if event_type.startswith("REFUND") and payload.get("simulated"):
        action = "Test payment. No money moved. " + action
    detail = f"\nAmount: {currency} {amount}" if amount else ""
    plain = f"Hello,\n\n{action}\n\nBooking reference: {reference}{detail}\nShow ID: {payload.get('show_id', 'unknown')}\n"
    html = (
        "<html><body>"
        f"<p>Hello,</p><p>{action}</p>"
        f"<p>Booking reference: <strong>{reference}</strong><br>"
        f"Status: {status}<br>Show ID: {payload.get('show_id', 'unknown')}"
        f"{f'<br>Amount: {currency} {amount}' if amount else ''}</p>"
        "</body></html>"
    )
    if event_type == "BOOKING_CONFIRMED":
        from urllib.parse import quote
        base = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
        link = f"{base}/bookings/{quote(str(payload['booking_id']), safe='')}"
        plain += f"\nView tickets and download PDF: {link}\nSign in with your booking account."
        html = html.replace("</body>", f'<p><a href="{escape(link)}">View tickets and download PDF</a></p>'
                            '<p>Sign in with your booking account. Show one QR code per seat at entry.</p></body>')
    return subject, plain, html


def send_email(recipient: str, subject: str, plain: str, html: str) -> None:
    if EMAIL_PROVIDER == "ses":
        import boto3

        client = boto3.client("ses", region_name=os.getenv("AWS_REGION", "ap-south-1"))
        client.send_email(
            Source=EMAIL_FROM,
            Destination={"ToAddresses": [recipient]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": plain, "Charset": "UTF-8"},
                    "Html": {"Data": html, "Charset": "UTF-8"},
                },
            },
        )
        return
    if EMAIL_PROVIDER != "smtp":
        raise ValueError(f"Unsupported EMAIL_PROVIDER: {EMAIL_PROVIDER}")

    message = EmailMessage()
    message["From"] = EMAIL_FROM
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(plain)
    message.add_alternative(html, subtype="html")
    host = os.getenv("SMTP_HOST", "127.0.0.1")
    port = int(os.getenv("SMTP_PORT", "1025"))
    with smtplib.SMTP(host, port, timeout=5) as smtp:
        username = os.getenv("SMTP_USERNAME", "")
        password = os.getenv("SMTP_PASSWORD", "")
        if os.getenv("SMTP_USE_TLS", "false").lower() == "true":
            smtp.starttls()
        if username:
            smtp.login(username, password)
        smtp.send_message(message)


def claim_delivery(event: dict) -> bool:
    """Create/detect the dedupe record; return false for an already-sent email."""
    payload = event["payload"]
    with connect_db() as connection:
        connection.execute(
            """
            INSERT INTO notification_service.deliveries
                (event_id, event_type, booking_id, user_id, status)
            VALUES (%s, %s, %s, %s, 'PENDING')
            ON CONFLICT (event_id) DO NOTHING
            """,
            (event["event_id"], event["event_type"], payload["booking_id"], payload["user_id"]),
        )
        row = connection.execute(
            "SELECT status FROM notification_service.deliveries WHERE event_id = %s FOR UPDATE",
            (event["event_id"],),
        ).fetchone()
        if row[0] == "SENT":
            return False
        connection.execute(
            """
            UPDATE notification_service.deliveries
            SET status = 'SENDING', attempt_count = attempt_count + 1, last_error = NULL
            WHERE event_id = %s
            """,
            (event["event_id"],),
        )
        return True


def mark_delivery(event_id: str, status: str, error: str | None = None) -> None:
    with connect_db() as connection:
        connection.execute(
            """
            UPDATE notification_service.deliveries
            SET status = %s, last_error = %s,
                sent_at = CASE WHEN %s = 'SENT' THEN now() ELSE sent_at END
            WHERE event_id = %s
            """,
            (status, error[:2000] if error else None, status, event_id),
        )


def deliver_event(event: dict) -> None:
    if event.get("event_type") not in SUPPORTED_EVENTS:
        return
    if not claim_delivery(event):
        logger.info("Skipping duplicate notification event %s", event["event_id"])
        return
    try:
        recipient, name = resolve_recipient(int(event["payload"]["user_id"]))
        subject, plain, html = render_email(event)
        send_email(recipient, subject, plain.replace("Hello,", f"Hello {name},", 1), html.replace("Hello,", f"Hello {escape(name)},", 1))
    except Exception as exc:
        mark_delivery(event["event_id"], "FAILED", str(exc))
        raise
    mark_delivery(event["event_id"], "SENT")
    logger.info("Delivered %s for booking %s", event["event_type"], event["payload"]["booking_id"])


def consumer_loop() -> None:
    while True:
        try:
            consume_notifications()
        except Exception:
            logger.exception("Rejoining notification consumer group")
            time.sleep(3)


def consume_notifications() -> None:
    consumer = KafkaConsumer(
        BOOKING_EVENTS_TOPIC,
        bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS,
        group_id=NOTIFICATION_GROUP_ID,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        value_deserializer=lambda value: json.loads(value.decode("utf-8")),
        max_poll_records=1,
    )
    dead_letter_producer = None
    try:
        dead_letter_producer = KafkaProducer(
            bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS,
            acks="all",
            value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode("utf-8"),
        )
        for record in consumer:
            event = record.value
            try:
                for attempt in range(MAX_DELIVERY_ATTEMPTS):
                    try:
                        deliver_event(event)
                        break
                    except Exception:
                        if attempt + 1 == MAX_DELIVERY_ATTEMPTS:
                            raise
                        time.sleep(min(2 ** attempt, 10))
            except psycopg.OperationalError:
                raise  # Leave the offset uncommitted while PostgreSQL is unavailable.
            except Exception as exc:
                dead_letter_producer.send(
                    f"{BOOKING_EVENTS_TOPIC}.dlq",
                    key=record.key,
                    value={"source_topic": record.topic, "partition": record.partition, "offset": record.offset, "event": event, "failed_at": datetime.now(timezone.utc).isoformat(), "error": str(exc)[:2000]},
                ).get(timeout=10)
                logger.exception("Sent event %s to dead-letter topic", event.get("event_id"))
            consumer.commit()
    finally:
        consumer.close()
        if dead_letter_producer is not None:
            dead_letter_producer.close(timeout=10)


def create_app() -> Flask:
    app = Flask(__name__)

    @app.get("/health/live")
    def live():
        return jsonify({"status": "ok", "service": "notifications"})

    @app.post("/internal/send-email")
    def send_internal_email():
        supplied = request.headers.get("X-Internal-Service-Token", "")
        if not INTERNAL_SERVICE_TOKEN or not hmac.compare_digest(supplied, INTERNAL_SERVICE_TOKEN):
            return jsonify({"error": "internal authentication required"}), 401
        body = request.get_json(silent=True) or {}
        recipient = body.get("recipient", "")
        subject = body.get("subject", "")
        plain = body.get("text", "")
        markup = body.get("html", "")
        if not all(isinstance(value, str) and value.strip() for value in (recipient, subject, plain, markup)):
            return jsonify({"error": "recipient, subject, text, and html are required"}), 400
        try:
            send_email(recipient, subject, plain, markup)
        except Exception:
            logger.exception("Internal transactional email delivery failed")
            return jsonify({"error": "email delivery failed"}), 503
        return jsonify({"status": "sent"}), 202

    @app.get("/health/ready")
    def ready():
        try:
            with connect_db() as connection:
                connection.execute("SELECT 1")
            from kafka import KafkaAdminClient

            admin = KafkaAdminClient(bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS, request_timeout_ms=1500)
            admin.list_topics()
            admin.close()
        except Exception as exc:
            return jsonify({"status": "not_ready", "error": str(exc)[:300]}), 503
        return jsonify({"status": "ok", "service": "notifications"})

    return app


if __name__ == "__main__":
    initialize_schema()
    worker = threading.Thread(target=consumer_loop, name="booking-event-consumer", daemon=True)
    worker.start()
    create_app().run(host="0.0.0.0", port=int(os.getenv("PORT", "5001")), threaded=True)
