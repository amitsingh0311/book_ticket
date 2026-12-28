# Booking recovery and verification

Set APP_ENV explicitly. Simulation requires development or testing and PAYMENT_PROVIDER=SIMULATED.
Configure Razorpay key ID, key secret and webhook secret together.

## Recovery

Pause checkout traffic, consumers and cleanup. Back up the database and verify DATABASE_URL.
From backend run **python -m scripts.reconcile_inventory** for a dry run.
Review stale bookings, expired holds and held seats without a valid reservation.
Investigate flagged paid bookings against the provider and outbox.
Run **python -m scripts.reconcile_inventory --apply** during the maintenance window,
then repeat the dry run. Resume services and check seat availability, outbox backlog,
consumer lag and dead-letter topics. Follow the [refund runbook](refunds.md)
before intervening in scheduled refunds.

## Regression checks

Set TEST_DATABASE_URL to a disposable empty PostgreSQL database.
Tests create and drop tables. Never point at application data.
From backend run **python -m pytest -q tests ../services/notifications**.
For latency run **python -m pytest -s tests/test_holds.py -k postgres_contention**.
Expect one 201 and 99 conflicts with one account, 20 workers and mocked Redis.
From frontend run **npm test** and **npm run build**.

In isolated Compose, migrate with Alembic, create a show, reserve seats and simulate
a payment. Check one confirmation and one email. Replay success, cancel and check
seat availability and a single refund obligation.
