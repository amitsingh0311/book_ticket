# API contracts

All application routes use `/api/v1`.

## Authentication

- `POST /auth/register` accepts `email` and `full_name`, creates a pending
  customer account, and sends a one-use password setup link. It returns `202`;
  the user receives tokens only after setting the password.
- `POST /auth/set-password` accepts the email link token and a password of at
  least 10 characters, verifies the email, activates the account, and returns
  access and refresh tokens.
- `POST /auth/verification/resend` sends a replacement setup link for pending
  accounts. Its response does not disclose whether an address exists.
- `POST /auth/password-reset/request` accepts an email and sends a one-use
  reset link when an active account exists; the response is generic.
- `POST /auth/password-reset/confirm` accepts the reset token and a new
  password, consumes the token, and revokes stored refresh sessions.
- `POST /auth/login` authenticates an active user and returns the same token
  pair.
- `POST /auth/refresh` rotates a refresh token. The previous token is revoked.
- `POST /auth/logout` revokes the supplied refresh token and returns `204`.
- `GET /users/me` requires `Authorization: Bearer <access-token>`.

Authentication failures return an object with an `error.code` and message.
Passwords are never included in responses.

## Catalogue

- `GET /events` supports `page`, `page_size`, `search`, `category`, `language`,
  and `city` query parameters.
- `GET /cities` returns cities with active events and scheduled shows.
- `GET /events/{id}` returns an active event.
- `GET /events/{id}/shows` returns scheduled shows with venue and auditorium
  details.
- `GET /shows/{id}` returns one scheduled show.
- `GET /shows/{id}/seats` returns show-specific seat inventory, price, status,
  and version. This is display data; hold creation revalidates in the database.
- `POST /shows/{id}/holds` requires a bearer token and `Idempotency-Key`, and
  atomically holds up to ten available seats for five minutes.
- `GET /holds/{id}` and `DELETE /holds/{id}` allow the owner to inspect or
  release a hold.
- `POST /bookings` creates a pending booking from an owned active hold.
- `GET /bookings` and `GET /bookings/{id}` return booking history and details.
- `POST /payments` starts a payment using the configured provider. In
  `SIMULATED` mode, `POST /payments/{id}/simulate` produces an outcome. In
  `RAZORPAY` mode, the response contains a provider order for Checkout and
  `POST /payments/{id}/verify` validates the Checkout signature.
- `POST /webhooks/payments` remains the simulated callback; production-style
  Razorpay callbacks use `POST /webhooks/razorpay`.
- `POST /bookings/{id}/cancel` releases eligible confirmed seats while
  preserving booking history.

## Example customer sequence

Start registration:

```http
POST /api/v1/auth/register
Content-Type: application/json
```

```json
{"email":"customer@example.com","full_name":"Customer"}
```

The email contains a link to set a password. Setup and reset links expire after
30 minutes and can only be used once. Password action tokens are stored as
hashes. Email delivery uses the Notifications service; local mail is visible in
Mailpit.

Hold seats:

```http
POST /api/v1/shows/1/holds
Authorization: Bearer <access-token>
Idempotency-Key: hold-001
Content-Type: application/json
```

```json
{"show_seat_ids":[1,2]}
```

The response includes `hold_id`, `expires_at`, and the price total. A retry
with the same key and body returns the same response. A different body with
the same key returns `409 IDEMPOTENCY_KEY_REUSED`.

Create a booking with the returned hold ID, start payment with the booking ID,
then simulate success. In the local single-process mode, payment and booking
confirmation still use the legacy atomic transaction.

When `PAYMENT_SERVICE_URL` is configured, the gateway forwards payment routes
to the Payments service. In this deployment the callback returns `202` after
payment state and a payment-outcome outbox row commit. The Booking/Inventory
consumer then validates the hold and updates the booking asynchronously; poll
`GET /bookings/{id}` until its status changes from `PENDING_PAYMENT`. A late
success transitions the booking to `EXPIRED` and the payment to
`REFUND_REQUIRED` through a compensating event.

The private `GET /internal/users/{id}/email` endpoint is used only by
Notifications and requires the configured `X-Internal-Service-Token` header.
