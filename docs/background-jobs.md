# Background jobs

Celery Beat schedules `holds.cleanup_expired` every 30 seconds. The task
claims up to 100 expired active holds using PostgreSQL `FOR UPDATE SKIP LOCKED`,
releases their held show seats, increments seat versions, and marks the holds
`EXPIRED` in one transaction.

Run locally from `backend/`:

```powershell
.\.venv\Scripts\celery.exe -A celery_worker.celery worker --loglevel=INFO --pool=solo
.\.venv\Scripts\celery.exe -A celery_worker.celery beat --loglevel=INFO
```

The Windows `solo` pool is for learning only. Linux deployment will use
Celery’s normal worker pool. Redis transports the task; PostgreSQL remains the
authority for expiration and seat state.

The outbox worker task `outbox.process_pending` claims pending events with the
same batch-and-lock approach, publishes them to Kafka, and marks them processed
after the broker acknowledges the message. A crash between publish and commit
can publish a duplicate, so consumers deduplicate using the stable outbox event
ID. Celery Beat runs the publisher every two seconds.

The Notifications service consumes `booking.events.v1`, resolves the recipient
through the token-protected Auth API, and sends `BOOKING_CONFIRMED` and
`BOOKING_CANCELLED` email. It records delivery state in its owned
`notification_service.deliveries` table. SMTP is the local provider (Mailpit
in Compose); SES can be selected with `EMAIL_PROVIDER=ses`. After three failed
attempts, the event is copied to `booking.events.v1.dlq` and the offset is
committed so the partition can continue. Delivery is at-least-once: a process
crash after the email provider accepts a message but before the database marks
it sent can cause a duplicate email on replay.
