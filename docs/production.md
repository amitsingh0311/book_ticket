# Production release and recovery

The release targets a single Linux Docker host. Local development still uses
`docker-compose.local.yml`. Its published ports bind to IPv4 loopback after
container recreation. Back up existing volumes before changing environments.
Never use the tests against a shared database. The test fixtures drop tables.

## Build and review

GitHub Actions tests pull requests and pushes to main. A manual run or a
`v*` tag also packages three images, a checksum, Compose and operations files.
The job has read-only repository permissions. It publishes no registry images
and has no access to the destination host. Use artifacts from a trusted,
reviewed commit. A checksum detects corruption but does not authenticate the
publisher.

## Host preparation

- Provision PostgreSQL 16, persistent Redis with logical databases 0 through 3
  and a private Kafka cluster with the application's topics. Kafka clients use
  a private plaintext connection. Keep it on a protected network. Reserve the
  Redis instance for this installation. Configure a verified SES sender and an
  instance role accessible to the two mail containers.
- Point the public DNS hostname at the host and allow ports 80 and 443 for
  Caddy. Keep the API and its single trusted proxy on a private Docker network.
  Caddy serves the SPA and forwards the API and Socket.IO. Gunicorn runs one
  threaded process for polling sessions. This topology runs the catalogue,
  booking and payment routes together. Queue workers and mail run separately.
- Copy `infra/release/.env.example` from the source checkout to a private
  file outside the repository, for example `/etc/tonight/release.env`.
  Limit access to the deploy user. Supply the bare public hostname, independent
  random app secrets (at least 32 characters each), URL-safe database
  credentials, and the Redis base URL without a trailing slash or DB number.
  Use an encrypted disk for the absolute backup directory. Avoid exporting
  conflicting shell variables because Compose prioritises them.
- Start with Razorpay TEST credentials and the corresponding webhook secret.
  Follow [payment verification](razorpay.md) and [refund operations](refunds.md).
  LIVE requires a deliberate mode and key switch. Automated Razorpay refunds
  default to off. Check provider permissions and outstanding reviews before
  enabling them. Never exercise live payments as a deployment probe.

## Deploy a reviewed release

Extract the Actions artifact in its own directory. Take a managed database
snapshot before a schema change. Check for in-flight bookings and drain traffic
for incompatible changes. From the extracted directory run

```sh
sh infra/release/deploy.sh /etc/tonight/release.env FULL_40_CHARACTER_COMMIT_SHA
```

The script validates Compose, checks the archive, loads the images, checks
application settings, takes a pre-migration backup and starts the services.
The migration container must succeed before the application starts. Check
the public catalogue, a sign-in, test checkout, notification delivery and
the gateway webhook before admitting traffic. Readiness covers PostgreSQL
and Redis. Check Kafka consumers, SES and scheduler execution separately.

## Monitoring

Prometheus listens on host loopback port 9090. Five rules cover API loss,
5xx responses, slow requests, overdue reconciliation/refund/outbox work and
failed backlog sampling. Configure a destination such as Alertmanager for
external paging. Review the finance screen for cases awaiting manual review.
Check scheduler and worker logs before retrying jobs. Reconcile provider IDs
and amounts before any manual refund.

API request logs include a generated request ID, endpoint name, status and
latency. The default Docker local driver rotates logs. For central collection
configure a trusted TLS syslog endpoint in `SYSLOG_TLS_ADDRESS` and export
`CENTRAL_LOGS=1` before running the deployment script. The overlay
uses Compose's `!override` tag. Use the same overlay on every deployment.
Restrict access to logs, which can include operational payment references.

## Backups and rollback

The backup service runs at startup and every 24 hours. It validates the
archive table of contents, retains approximately 14 days and reports unhealthy
when no archive is newer than 26 hours. Replicate encrypted copies off-host.
The dump covers a single application database. Keep role definitions, broker
recovery and infrastructure backups separately. Use a pg_dump client at least
as new as the database server when changing the PostgreSQL version.

Run the following against a separate recovery PostgreSQL server with PGHOST,
PGUSER and credentials set for a role that can create databases.

```sh
sh infra/release/restore-drill.sh /secure/path/tonight-TIMESTAMP.dump
```

The drill restores into a fresh database, reports the migration and row counts,
then drops only that drill database. Compare counts with the source snapshot.
For actual recovery, restore into a new persistent database, verify the schema
and totals and reconcile post-snapshot payments before switching traffic.
For a compatible code rollback, load the previous verified images and run
Compose with the prior RELEASE_TAG and `--no-build --no-deps` for the
application services. Do not automatically downgrade the database.
