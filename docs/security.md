# Security controls

## Passwords and tokens

Argon2 hashes passwords. Registration asks for name and email, then sends a
30-minute, single-use password setup link. Password recovery uses the same
single-use token pattern. Only SHA-256 hashes of these action tokens and
refresh tokens are stored in PostgreSQL. Password reset revokes stored refresh
sessions; already-issued access JWTs remain valid until their short expiry.

## Rate limits

The fixed-window limiter uses Redis counters:

- `rate:register:<client-ip>`: five requests per 60 seconds
- `rate:login:<client-ip>`: five requests per 60 seconds
- `rate:verification-resend:<client-ip>`: five requests per 60 seconds
- `rate:password-reset:<client-ip>`: five requests per 60 seconds
- `rate:hold:user:<user-id>`: twenty requests per 60 seconds

Authentication answers “who is this?”; authorization answers “may this user
perform this action?” Admin catalogue writes use the authenticated user's
`role=ADMIN` value and return `403 ADMIN_REQUIRED` for ordinary customers.

`INCR` creates the counter and `EXPIRE` sets its window. A `429 RATE_LIMITED`
response means the limit was exceeded. The current implementation fails open
when Redis is unavailable because rate limiting is not allowed to change
PostgreSQL inventory correctness; production should add monitoring and decide
whether authentication limits should fail closed.

## Request and response protection

`MAX_CONTENT_LENGTH` defaults to 16 KiB. Responses include `nosniff`, `DENY`
frame protection, and a strict referrer policy. CORS is restricted to
`CORS_ORIGIN`, which is `http://localhost:5173` locally.

Before deployment, replace development secrets, use HTTPS, restrict CORS to
the real frontend origin, and remove secrets from all logs.

The Notifications service retrieves addresses from the private Auth route
`GET /api/v1/internal/users/{id}/email`. It requires the shared
`INTERNAL_SERVICE_TOKEN` in the `X-Internal-Service-Token` header; configure a
long random value for local Compose and a managed secret in production. Local
Kafka uses plaintext and is only suitable for a trusted development network.
Production Kafka requires TLS/SASL and network restrictions.
