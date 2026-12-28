# Phase 8 recovery drill

Run from the repository root with Docker Desktop, PowerShell and Python 3.
Reserve phase8lab for this disposable project. The Stop action deletes only
that project's containers and volumes. The stack has no published ports and
uses simulated payments and Mailpit. Start with an empty project.

    ./load-tests/phase7-stack.ps1 Check -Project phase8lab
    ./load-tests/phase7-stack.ps1 Start -Project phase8lab
    python -u load-tests/phase8.py kafka:1 refund:2 crash:3 replay:4 redis:5 expiry:6 database:7
    Get-Content load-tests/phase8-audit.sql -Raw | docker exec -i phase8lab-postgres-1 psql -v ON_ERROR_STOP=1 -U ticket_app -d ticket_booking
    ./load-tests/phase7-stack.ps1 Stop -Project phase8lab

Allow several minutes. Do not disable Python assertions. The harness checks
Compose labels and fixture IDs before stopping containers. Use a fresh stack
for the full sequence. Individual scenarios need an unused seat and account.
The audit expects the full sequence. If cleanup or delivery is still in flight,
inspect the outbox and run the audit again after the next cleanup interval.

| Fault | Required evidence |
| --- | --- |
| Kafka stopped during simulated success | Pending outbox row before restart, eventual confirmation, delivery and idempotent retry |
| Late success | Expired booking and one completed simulated refund |
| Consumer exits before offset commit | A test process in the API container exits immediately after the real handler returns. The restored group catches up with one confirmation audit and outbox row |
| Reordered events | Publish a stale failure and two copies of success before resuming the outbox. Confirm one booking without a refund |
| Redis stopped | Hold persists and retry returns the same ID |
| Worker stopped | Force expiry, wait beyond one cleanup interval, restart worker and check inventory |
| PostgreSQL restarted during hold | Lock the idempotency table, observe the blocked write, restart, check rollback and retry twice with the same key |

## Recovery behaviour

Offset commits happen after record processing. A commit failure causes a
consumer to rejoin its group. Already-applied events retain their database
markers. The booking consumer validates the payment and booking against the
shared database, so this approach depends on the current shared schema.
Database connection failures leave offsets uncommitted. Inspect application
logs for repeated rejoin failures and check dead-letter topics for poison
records. Confirm database state before replaying anything.

Redis failure temporarily removes rate limiting and realtime invalidation
from affected hold requests. PostgreSQL remains authoritative. Refresh
the seat map after recovery and allow cached results to expire. A client
that loses a write response should reuse its original idempotency key.

The drill does not establish exactly-once SMTP delivery if the mail process
crashes after sending but before persisting SENT. It does not test permanent
volume loss, multi-broker failover, or provider-side refund settlement.
