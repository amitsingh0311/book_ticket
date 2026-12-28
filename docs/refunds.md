# Full payment refunds

Eligible cancellations release inventory immediately. Late payments and
additional successful charges on confirmed bookings also require refunds.
The payment tracks one full INR refund independently of booking status.

## Deployment

Back up PostgreSQL, pause old workers and run `alembic upgrade head` from
backend before deploying updated services. Revision 0012 adds the refund
reference, reason, attempt counter and scheduling time. Do not downgrade
while refunds are in flight.

Run Beat and Celery workers for settlement, Kafka and the notification
service for email. Development simulation never moves money. Razorpay
submission is disabled by default. For sandbox testing use matching test
credentials in Payments and the worker, PAYMENT_PROVIDER=RAZORPAY,
RAZORPAY_WEBHOOK_SECRET in Payments and RAZORPAY_REFUNDS_ENABLED=true
in the worker. Live credentials with that flag permit real submissions.
Review obligations before enabling it. Sandbox testing remains outstanding.

Signed refund.created, refund.processed and refund.failed callbacks at
/api/v1/webhooks/razorpay expedite lookups for known refunds. Only a
verified provider lookup or submission response determines final status.

## Tracking and recovery

Authenticated booking history and detail include a refunds array with
amount, currency, payment ID, provider reference, reason, simulation flag,
status and update time. Completion, failure and review generate emails.

| State | Meaning |
| --- | --- |
| REFUND_REQUIRED | Queued if a due time exists. Older records without a due time need review. |
| REFUND_INITIATED | Worker claimed the request. A two-minute lease recovers interrupted work. |
| REFUND_PROCESSING | Reference known. The worker checks status using GET. |
| REFUNDED | Simulation completed or provider reported processed. Bank posting may take longer. |
| REFUND_FAILED | Explicit provider failure. |
| REFUND_REVIEW | Disabled provider, ambiguous details or exhausted retries. |

The worker checks the original charge, order, currency and amount before
submitting. Payment UUID is both receipt and X-Refund-Idempotency key.
Transient submission errors retry with the same body up to six attempts.
After an ambiguous response, a previously refunded charge is checked for a
matching receipt. Pending refunds are polled about every five minutes, up to
336 total attempts. Final status and notification commit together.

Inspect unresolved records with this read-only query.

```sql
SELECT id, booking_id, provider, provider_payment_id, provider_refund_id,
       amount, currency, status, refund_reason, refund_attempts, refund_due_at,
       failure_reason
FROM payments WHERE status LIKE 'REFUND%' AND status <> 'REFUNDED'
ORDER BY refund_due_at NULLS FIRST;
```

For failed, ambiguous or legacy records, match the payment, receipt, amount
and reference against the provider dashboard before any further action.
Do not reset references or submit a second refund. Enabling the flag does
not resubmit review records. Manual resolution requires operator reconciliation.

## Reproduce the simulation

Run from the repository root in PowerShell. Reserve phase9lab for disposable
testing. Stop removes that project's test volumes.

```powershell
./load-tests/phase7-stack.ps1 Start -Project phase9lab
backend/.venv/Scripts/python.exe load-tests/phase9.py
./load-tests/phase7-stack.ps1 Stop -Project phase9lab
```

See [Razorpay refund APIs](https://razorpay.com/docs/api/refunds/) and
[refund webhook events](https://razorpay.com/docs/webhooks/refunds/).
