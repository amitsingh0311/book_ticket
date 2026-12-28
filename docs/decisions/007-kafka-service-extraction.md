# ADR 007: Incremental service extraction with Kafka

## Decision

Keep the Flask API as the public gateway and preserve its `/api/v1` contract.
Run Catalog, Booking/Inventory, and Payments as separate HTTP processes, keep
Auth in the gateway, and run Booking/Inventory and Notifications as Kafka
consumers. Use PostgreSQL outbox rows for publication;
retain Redis and Celery for cache, rate limits, realtime coordination, and
scheduled work. Send local email through Mailpit SMTP and support SES in
production.

## Event flow

- `payment.events.v1` carries `PAYMENT_SUCCEEDED` and `PAYMENT_FAILED` from
  Payments to the Booking/Inventory saga consumer.
- `booking.events.v1` carries booking confirmation/cancellation for email and
  `PAYMENT_REFUND_REQUIRED` for the Payments refund-state consumer.
- Messages use a stable outbox `event_id`, event type/version, timestamp,
  aggregate identity, and payload. Consumers commit offsets only after their
  database effects; the consumer ledger makes repeated delivery safe.
- Consumers retry bounded failures and publish exhausted messages to a
  `.dlq` topic for inspection. Email delivery remains at-least-once because an
  SMTP/SES acceptance can precede a process crash before its `SENT` update.

## Consequences and migration status

Booking confirmation is now asynchronous in the Compose service deployment.
The frontend polls the existing booking API until the saga reaches a terminal
state. A late payment cannot take seats back; it produces `REFUND_REQUIRED`.

Catalog, Payments, Booking/Inventory, and Auth still use the legacy shared
PostgreSQL tables during this first extraction. Notifications owns a separate
`notification_service` schema. Moving remaining domains to separately owned
schemas/databases requires a data migration and is deliberately not simulated
by duplicating writes.

The original learning plan prohibited local Docker and starting with
microservices. The user has since changed those constraints; Compose and
incremental service extraction supersede those initial instructions.

## Security and deployment

The internal email lookup requires `X-Internal-Service-Token`. Local Kafka is
single-broker plaintext for development. A production deployment must provide
Kafka authentication/TLS, managed secrets, and durable multi-broker settings.
