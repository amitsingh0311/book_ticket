# Phase 7 load testing

Run in PowerShell at the repository root with Docker Desktop. The dedicated
phase7bench project uses simulated payments, Mailpit and fresh local volumes.
The Stop action removes only that benchmark project and its volumes.
Reserve the project name for disposable runs. Never point fixture scripts at live data.

    ./load-tests/phase7-stack.ps1 Check
    ./load-tests/phase7-stack.ps1 Start
    ./load-tests/phase7.ps1 -Modes browse,map,single,race,pay,soak
    ./load-tests/phase7-stack.ps1 Supplement
    ./load-tests/phase7.ps1 -Supplement -Modes confirm,single,race
    ./load-tests/phase7.ps1 -Supplement -Modes busy100,busy250,busy500,busy750,busy1000

Start ./load-tests/phase7-monitor.ps1 in a second terminal just before the first
burst. It samples container CPU, memory and database sessions every 10 seconds
plus command overhead. Stop after the last scenario. The checkout scenario
creates orders and submits simulated successes. The supplemental fixture creates
an independent show, accounts and 100 pending orders for the confirmation burst.
Run confirm within the five-minute hold lifetime. Run busy modes immediately
after race while its seats are still held. A failed threshold exits the runner
after recording all requested scenarios. Inspect individual status counts.

Wait for holds to expire and cleanup to run, then audit and tear down.

    Get-Content load-tests/phase7-audit.sql -Raw | docker exec -i phase7bench-postgres-1 psql -v ON_ERROR_STOP=1 -U ticket_app -d ticket_booking
    python load-tests/phase7_summary.py load-tests
    ./load-tests/phase7-stack.ps1 Stop

Expect zero mismatches. For a full successful run expect 100 confirmed bookings
per show, 100 successful payments per show and no remaining held seats.
Check for stuck pending orders or pending outbox rows separately.
A 202 only acknowledges payment processing. The database audit verifies
eventual confirmation. The read soak runs 20 VUs with one second think time
and a 3:1 event to seat-map ratio. Burst timings measure individual HTTP
requests including gateway queue time, excluding connection setup and Kafka
completion. Busy modes require all responses to be legitimate seat conflicts.

## Deployment notes

Apply Alembic revision 0011 for the hold lookup index. Schedule index creation
during low traffic on large tables. Restart gateway, catalogue, booking and
Celery workers with updated code. UPSTREAM_CONCURRENCY defaults to 10 per
upstream per gateway process. UPSTREAM_QUEUE_SECONDS defaults to 14. Multiple
gateway replicas multiply the limit. Budget against downstream pool sizes.
Queue expiry returns 503. Reuse the same idempotency key when retrying a
write whose outcome is unknown. Keep client timeouts longer than the queue
and upstream budgets combined or lower the queue budget to fit the client.
