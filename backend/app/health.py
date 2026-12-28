"""Health endpoints used by local development and future deployment probes."""

from flask import Blueprint, Response, current_app, jsonify
from datetime import datetime, timedelta, timezone

from prometheus_client import Gauge
from sqlalchemy import text, select, func

from app.models import OutboxEvent, Payment

from app.extensions import db
from app.common.metrics import metrics_payload

health_bp = Blueprint("health", __name__)
backlog = Gauge("ticket_booking_overdue_jobs", "Jobs overdue by more than five minutes", ["queue"])
sample_ok = Gauge("ticket_booking_backlog_sample_ok", "Database queue counters sampled successfully")


def sample_backlog():
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=5)
    queues = {
        "reconciliation": select(func.count(Payment.id)).where(
            Payment.provider == "RAZORPAY", Payment.status.in_(["INITIATED", "FAILED"]),
            Payment.check_due_at < cutoff),
        "refunds": select(func.count(Payment.id)).where(
            Payment.status.in_(["REFUND_REQUIRED", "REFUND_INITIATED", "REFUND_PROCESSING"]),
            Payment.refund_due_at < cutoff),
        "outbox": select(func.count(OutboxEvent.id)).where(
            OutboxEvent.status == "PENDING", OutboxEvent.available_at < cutoff),
    }
    try:
        values = db.session.execute(select(*(q.scalar_subquery() for q in queues.values()))).one()
        for name, count in zip(queues, values):
            backlog.labels(name).set(count)
        sample_ok.set(1)
    except Exception:
        db.session.rollback()
        sample_ok.set(0)


@health_bp.get("/metrics")
def metrics():
    """Expose aggregate process and queue metrics without per-customer labels."""
    if current_app.config["APP_ENV"] == "production":
        sample_backlog()
    return Response(metrics_payload(), mimetype="text/plain; version=0.0.4")


@health_bp.get("/health/live")
def liveness():
    """Process-level probe: no dependency call is made here."""
    return jsonify({"status": "ok", "check": "liveness"}), 200


@health_bp.get("/health/ready")
def readiness():
    """Dependency probe: reports degraded readiness instead of claiming success."""
    checks = {}
    ready = True

    try:
        db.session.execute(text("SELECT 1"))
        checks["postgresql"] = "ok"
    except Exception:
        db.session.rollback()
        checks["postgresql"] = "unavailable"
        ready = False

    try:
        redis_client = current_app.extensions["redis"]
        redis_client.ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "unavailable"
        ready = False

    return jsonify({"status": "ok" if ready else "not_ready", "checks": checks}), (
        200 if ready else 503
    )
