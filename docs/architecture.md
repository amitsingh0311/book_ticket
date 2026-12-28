# Architecture

The project is moving from a Flask modular monolith toward a service-oriented
system behind the existing Flask public API. Catalog, Booking/Inventory, and
Payments run as separate HTTP processes and route through the gateway without
changing frontend paths. A separate Booking/Inventory consumer applies
payment outcomes as a saga. Notifications is a separate Kafka consumer with
its own `notification_service` schema. It sends confirmation and cancellation
emails through SMTP or SES. Domain tables still use the legacy shared
PostgreSQL schema during this extraction stage; service-owned schema migration
remains a later data migration.

The booking transaction writes an outbox row in PostgreSQL. Celery Beat invokes
the outbox publisher, which publishes versioned messages to `booking.events.v1`
and marks rows processed only after Kafka acknowledges them. Delivery is
at-least-once; consumers deduplicate on `event_id`. Failed notification events
after bounded retries are sent to `booking.events.v1.dlq` for inspection and
replay. Kafka is for business events; Redis remains for cache, TTL hints,
rate limits, Celery transport, and WebSocket coordination.

Local development uses Docker Compose for PostgreSQL, Redis, Kafka, Mailpit,
the API gateway, Catalog, Payments, the Booking/Inventory saga consumer,
Celery, and Notifications. Native Flask development remains available for the
API and Catalog.

