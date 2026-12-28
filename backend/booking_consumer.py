"""Booking/Inventory saga consumer for Payment service outcomes."""

import json
import logging
import os
import time

from kafka import KafkaConsumer, KafkaProducer
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeout

from app.bookings.transitions import apply_outcome
from app.extensions import db
from app.factory import create_app
from app.models import Booking, ConsumedDomainEvent, Payment, OutboxEvent
from app.common.cache import cache_delete
from app.realtime import publish_seat_status


logger = logging.getLogger("booking-consumer")
CONSUMER_NAME = "booking-inventory-payment-outcomes"


def handle_payment_event(app, event: dict) -> None:
    """Apply a payment outcome and its booking effects in one DB transaction."""
    event_id = event["event_id"]
    payload = event["payload"]
    booking_id = payload["booking_id"]
    outcome = payload["outcome"]
    status_update = None
    seat_ids: list[int] = []
    show_id = None
    version = 0
    with app.app_context():
        with db.session.begin():
            already_processed = db.session.get(
                ConsumedDomainEvent,
                {"event_id": event_id, "consumer": CONSUMER_NAME},
            )
            if already_processed:
                return

            booking = db.session.scalar(
                db.select(Booking).where(Booking.id == booking_id).with_for_update()
            )
            if not booking:
                raise ValueError(f"Booking {booking_id} does not exist")
            payment = db.session.get(Payment, payload["payment_id"])
            if not payment or payment.booking_id != booking.id:
                raise ValueError("Payment does not belong to this booking")
            # Payment outcomes can arrive out of order. The committed payment
            # and its outbox row were written together in the shared database.
            if payment.status == outcome and not db.session.scalar(
                db.select(OutboxEvent.id).where(
                    OutboxEvent.aggregate_id == payment.id,
                    OutboxEvent.event_type == "PAYMENT_REFUND_REQUIRED",
                ).limit(1)
            ):
                status_update, show_id, seat_ids, version = apply_outcome(booking, payload)
            elif outcome not in {"FAILED", "SUCCESS"}:
                raise ValueError("Unknown payment outcome")
            db.session.add(ConsumedDomainEvent(event_id=event_id, consumer=CONSUMER_NAME))

        if status_update == "CONFIRMED" and show_id is not None:
            cache_delete(f"catalogue:show:{show_id}:seats")
            publish_seat_status(show_id, seat_ids, "BOOKED", version)
        elif status_update == "EXPIRED":
            logger.warning("Payment succeeded after booking %s became unavailable; refund required", booking_id)


def consume(app) -> None:
    consumer = KafkaConsumer(
        app.config["PAYMENT_EVENTS_TOPIC"],
        bootstrap_servers=app.config["KAFKA_BOOTSTRAP_SERVERS"].split(","),
        group_id=CONSUMER_NAME,
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        value_deserializer=lambda value: json.loads(value.decode("utf-8")),
        max_poll_records=1,
    )
    dead_letter = None
    try:
        dead_letter = KafkaProducer(
            bootstrap_servers=app.config["KAFKA_BOOTSTRAP_SERVERS"].split(","),
            acks="all",
            value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode("utf-8"),
        )
        for record in consumer:
            for attempt in range(5):
                try:
                    handle_payment_event(app, record.value)
                    break
                except (OperationalError, PoolTimeout):
                    raise  # Rejoin without acknowledging a temporary database failure.
                except Exception as exc:
                    logger.exception("Could not process payment event at %s:%s", record.partition, record.offset)
                    if attempt == 4:
                        dead_letter.send(
                            f"{app.config['PAYMENT_EVENTS_TOPIC']}.dlq",
                            key=record.key,
                            value={"source_topic": record.topic, "partition": record.partition, "offset": record.offset, "event": record.value, "error": str(exc)[:2000]},
                        ).get(timeout=10)
                        logger.error("Sent payment event %s to dead-letter topic", record.value.get("event_id"))
                    else:
                        time.sleep(min(2 ** attempt, 10))
            consumer.commit()
    finally:
        consumer.close()
        if dead_letter is not None:
            dead_letter.close(timeout=10)


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    app = create_app()
    while True:
        try:
            consume(app)
        except Exception:
            logger.exception("Restarting payment consumer from last committed offset")
            time.sleep(3)


if __name__ == "__main__":
    main()
