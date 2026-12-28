"""Publish committed domain events from PostgreSQL to Kafka."""

from datetime import datetime, timezone
import json

from celery import shared_task
from kafka import KafkaProducer

from app.extensions import db
from app.tasks import worker_app
from app.models import OutboxEvent


@shared_task(name="outbox.process_pending", autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def process_pending_outbox(batch_size: int = 100) -> int:
    """Publish outbox rows at least once; consumers deduplicate by event ID."""
    app = worker_app()
    published = 0
    producer = None
    try:
        with app.app_context():
            with db.session.begin():
                events = db.session.scalars(
                    db.select(OutboxEvent)
                    .where(OutboxEvent.status == "PENDING", OutboxEvent.available_at <= datetime.now(timezone.utc))
                    .order_by(OutboxEvent.created_at)
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                ).all()
                if not events:
                    return 0
                producer = KafkaProducer(
                    bootstrap_servers=app.config["KAFKA_BOOTSTRAP_SERVERS"].split(","),
                    acks="all",
                    retries=5,
                    value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode("utf-8"),
                )
                for event in events:
                    message = {
                        "event_id": event.id,
                        "event_type": event.event_type,
                        "event_version": 1,
                        "occurred_at": event.created_at.isoformat(),
                        "aggregate": {"type": event.aggregate_type, "id": event.aggregate_id},
                        "payload": event.payload,
                    }
                    producer.send(
                        app.config["PAYMENT_EVENTS_TOPIC"]
                        if event.event_type in {"PAYMENT_SUCCEEDED", "PAYMENT_FAILED"}
                        else app.config["BOOKING_EVENTS_TOPIC"],
                        key=event.aggregate_id.encode("utf-8"),
                        value=message,
                    ).get(timeout=10)
                    event.status = "PROCESSED"
                    event.processed_at = datetime.now(timezone.utc)
                    published += 1
        return published
    finally:
        if producer is not None:
            producer.close(timeout=10)

