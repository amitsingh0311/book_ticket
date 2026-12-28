"""Payments service HTTP entry point and refund outcome consumer."""

import json
import logging
import os
import threading
import time

from flask import jsonify, request
from kafka import KafkaConsumer, KafkaProducer
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeout

from app.extensions import db
from app.factory import create_app
from app.bookings.transitions import schedule_refund
from app.models import ConsumedDomainEvent, Payment


CONSUMER_NAME = "payment-refund-outcomes"


def consume_refunds(app) -> None:
    consumer = KafkaConsumer(
        app.config["BOOKING_EVENTS_TOPIC"],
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
            event = record.value
            if event.get("event_type") == "PAYMENT_REFUND_REQUIRED":
                for attempt in range(5):
                    try:
                        with app.app_context(), db.session.begin():
                            marker = db.session.get(
                                ConsumedDomainEvent,
                                {"event_id": event["event_id"], "consumer": CONSUMER_NAME},
                            )
                            if not marker:
                                payment = db.session.scalar(
                                    db.select(Payment).where(Payment.id == event["payload"]["payment_id"]).with_for_update()
                                )
                                if not payment:
                                    raise ValueError("Refund event references an unknown payment")
                                if payment.status == "SUCCESS":
                                    schedule_refund(payment, event["payload"]["reason"])
                                db.session.add(ConsumedDomainEvent(event_id=event["event_id"], consumer=CONSUMER_NAME))
                        break
                    except (OperationalError, PoolTimeout):
                        raise  # Rejoin without acknowledging a temporary database failure.
                    except Exception as exc:
                        logging.getLogger("payment-service").exception("Could not process refund outcome")
                        if attempt == 4:
                            dead_letter.send(
                                f"{app.config['BOOKING_EVENTS_TOPIC']}.dlq",
                                key=record.key,
                                value={"source_topic": record.topic, "partition": record.partition, "offset": record.offset, "event": event, "error": str(exc)[:2000]},
                            ).get(timeout=10)
                        else:
                            time.sleep(min(2 ** attempt, 10))
            consumer.commit()
    finally:
        consumer.close()
        if dead_letter is not None:
            dead_letter.close(timeout=10)


def refund_consumer(app):
    while True:
        try:
            consume_refunds(app)
        except Exception:
            logging.getLogger("payment-service").exception("Rejoining refund consumer group")
            time.sleep(3)


application = create_app()
application.config["PAYMENTS_ASYNC"] = True


@application.before_request
def payment_surface_only():
    if not (
        request.path == "/api/v1/payments"
        or request.path.startswith("/api/v1/payments/")
        or request.path in {"/api/v1/webhooks/payments", "/api/v1/webhooks/razorpay"}
        or request.path.startswith("/health/")
    ):
        return jsonify({"error": {"code": "NOT_FOUND", "message": "Not found."}}), 404


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    threading.Thread(target=refund_consumer, args=(application,), name="payment-refund-consumer", daemon=True).start()
    application.run(host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "5003")))
