"""Scheduled cleanup for expired holds."""

from datetime import datetime, timezone

from celery import shared_task
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.tasks import worker_app
from app.models import SeatHold, ShowSeat
from app.common.cache import cache_delete
from app.realtime import publish_seat_status


@shared_task(name="holds.cleanup_expired", autoretry_for=(Exception,), retry_backoff=True, max_retries=3)
def cleanup_expired_holds(batch_size: int = 100) -> int:
    """Release one claimed batch; retries are safe because state transitions are idempotent."""
    app = worker_app()
    released = 0
    updates = []
    with app.app_context():
        now = datetime.now(timezone.utc)
        with db.session.begin():
            holds = db.session.scalars(
                db.select(SeatHold)
                .options(selectinload(SeatHold.items))
                .where(SeatHold.status == "ACTIVE", SeatHold.expires_at <= now)
                .order_by(SeatHold.id)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            ).all()
            if not holds:
                return 0
            seat_ids = {item.show_seat_id for hold in holds for item in hold.items}
            seats = db.session.scalars(
                db.select(ShowSeat).where(ShowSeat.id.in_(seat_ids))
                .order_by(ShowSeat.id).with_for_update()
            ).all()
            changed = {}
            for seat in seats:
                if seat.status == "HELD":
                    seat.status = "AVAILABLE"
                    seat.version += 1
                    changed.setdefault(seat.show_id, []).append((seat.id, seat.version))
            for hold in holds:
                hold.status = "EXPIRED"
            released = len(holds)
            for show_id, rows in changed.items():
                updates.append((show_id, [i for i, _ in rows], max(v for _, v in rows)))
        for show_id, ids, version in updates:
            cache_delete(f"catalogue:show:{show_id}:seats")
            publish_seat_status(show_id, ids, "AVAILABLE", version)
    return released
