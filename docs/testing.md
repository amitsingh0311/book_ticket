# Testing

Run backend tests from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The current suite covers liveness, readiness failure reporting, registration,
duplicate registration, login, protected profile access, invalid credentials,
refresh-token rotation, logout revocation, seat-hold atomicity, booking and
payment idempotency, webhook duplicates, cancellation, background jobs,
security failures, and Socket.IO room membership. The 100-request live
contention experiment is documented in `docs/load-testing.md`.

The service extraction adds gateway forwarding, asynchronous payment saga,
consumer idempotency, and late-payment refund-required cases. Run notification
template tests separately from the repository root:

```powershell
backend\.venv\Scripts\python.exe -m pytest services\notifications\test_notification_service.py
```

The frontend has separate Vitest and production build commands: `npm test` and
`npm run build` from `frontend/`.
