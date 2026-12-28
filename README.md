# Ticket Booking System

For deployment, backups, monitoring and release checks, see the
[production runbook](docs/production.md).

For refund tracking, migration 0012 and worker configuration, see the
[refund runbook](docs/refunds.md). Razorpay refunds are disabled by default.

Learning-focused BookMyShow-style ticket booking system. The master plan in
`TICKET_BOOKING_SYSTEM_MASTER_PLAN.md` is the source of truth.

## Current architecture

The existing Flask API remains the public gateway and keeps the current API
paths. Catalogue routes can be routed to the standalone Catalog service with
`CATALOG_SERVICE_URL`; Payment routes can be routed to their own process with
`PAYMENT_SERVICE_URL`. Booking and seat inventory routes can be sent to the
Booking/Inventory service; a separate consumer applies Kafka payment outcomes.
Notifications is a separate Kafka consumer for email. Services currently share the legacy
PostgreSQL tables during extraction; PostgreSQL remains authoritative and
Redis keeps its cache, rate-limit, realtime, and Celery roles.

## Local dependencies

Start the local PostgreSQL, Redis, Kafka, Mailpit, API gateway, Catalog,
Booking/Inventory, Payments, saga consumer, Celery, and Notifications services:

```powershell
docker compose --env-file backend/.env -f docker-compose.local.yml up -d --build
```

Before the first start, copy `backend/.env.example` to `backend/.env`, set
`INTERNAL_SERVICE_TOKEN` to the same long random value used by the API and
Notifications service, and set the same `JWT_SECRET_KEY` for API, Catalog,
and Payments. Pass that file to Compose so the shared values are interpolated:

```powershell
docker compose --env-file backend/.env -f docker-compose.local.yml up -d --build
```
For an existing local database, apply migrations with Alembic before relying
on the API container. Mailpit's inbox is at `http://localhost:8025`.

For native Flask development, run the API at port 5000 and Catalog at port
5002 (`python catalog_service.py` from `backend/`), then set
`CATALOG_SERVICE_URL=http://127.0.0.1:5002` in `backend/.env`. This quick mode
keeps payments synchronous. Use Compose for the complete Kafka saga and email
flow. In native mode, set `KAFKA_BOOTSTRAP_SERVERS=localhost:9092` and the
internal service token, then run Celery worker and Beat for outbox publishing
and hold cleanup.

PostgreSQL is exposed on `localhost:5433` to avoid the existing native service
on port `5432`. Redis is exposed on `localhost:6379`, Kafka on `localhost:9092`,
and Mailpit SMTP/UI on ports `1025`/`8025`. Stop them when finished:

```powershell
docker compose -f docker-compose.local.yml down
```

The database data is retained in named Docker volumes. Remove those volumes
only when intentionally resetting local data.

The beginner-friendly system-design explanation is in
`docs/system-design-learning-guide.md`. The complete fresher walkthrough is
in `docs/complete-learning-walkthrough.md`. Detailed library explanations are
in `docs/libraries.md`. Frontend flow is in `docs/frontend.md`; admin
authorization is in `docs/admin.md`; observability is in
`docs/observability.md`; performance evidence is in
`docs/performance-report.md`. Database, API, concurrency, idempotency,
background-job, security, failure-testing, and deployment details are in the
other files under `docs/`.

Razorpay Test Mode setup and payment verification are documented in
`docs/razorpay.md`.

For copy-paste Windows PowerShell commands to run and verify the whole local
system, use `RUN_AND_CHECK_COMMANDS.md`.

Apply migrations and seed local catalogue data:

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe scripts/seed_catalogue.py
```

## Run the complete local flow

Use separate terminals:

```powershell
# Terminal 1 — complete backend stack
docker compose --env-file backend/.env -f docker-compose.local.yml up -d --build

# Terminal 2 — frontend
cd frontend
npm run dev -- --host=127.0.0.1
```

Open `http://127.0.0.1:5173/`. The API readiness response should show
PostgreSQL and Redis as `ok`. Register a customer, select seats, hold them,
and click Pay. Payments emits the outcome to Kafka; Booking/Inventory confirms
asynchronously, then Notifications sends an email visible in Mailpit.

Common failures:

- `503 not_ready`: check that PostgreSQL and Redis are reachable and that
  `backend/.env` uses PostgreSQL port `5433` and Redis port `6379`.
- No email appears in Mailpit: check Kafka, Celery worker and Beat, the
  Notifications health endpoint at `http://localhost:5001/health/ready`, and
  the internal service token shared by API and Notifications.
- `PAYMENT_SUCCESS` but booking remains pending: inspect the booking consumer,
  `payment.events.v1`, PostgreSQL migration `0009`, and the dead-letter topic.
- `ECONNREFUSED`: the Flask or Vite process is not running on its documented
  port.
- `EMAIL_ALREADY_REGISTERED`: use a new email or inspect the local database.
- `SEATS_UNAVAILABLE`: another hold owns the seat; this is an expected `409`.
- Celery cannot connect: verify Redis database `1` is reachable.

Security and controlled outage procedures are documented in
`docs/security.md` and `docs/failure-testing.md`.

## Backend quick start

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
Copy-Item .env.example .env
python run.py
```

The liveness endpoint is `http://localhost:5000/health/live`. Readiness is
`http://localhost:5000/health/ready` and returns HTTP 503 until PostgreSQL and
Redis are reachable.

To perform a read-only PostgreSQL connectivity check:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python scripts/check_postgres.py
```

## Frontend quick start

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```

Do not commit `.env` files. PostgreSQL and Redis installation instructions,
schema design, and milestone definitions are documented in the master plan.
