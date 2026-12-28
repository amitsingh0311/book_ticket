# Payments and reconciliation

## Customer recovery

Open My bookings → Pending → Resume checkout. While the hold is active,
the service checks previous attempts before reopening the same Razorpay order.
An authorization waits for confirmation. A failed attempt allows a retry.
If a lookup fails, check My bookings again before attempting another payment.

The service verifies the Checkout signature against the stored order ID and
webhook signatures against the raw request body. Both trigger an authenticated
[order payment lookup](https://razorpay.com/docs/api/orders/fetch-payments/).
Confirmation requires a matching order, amount, currency and captured charge.
The worker checks due orders every 30 seconds in batches of up to 20 with
two-minute leases. Checks begin after 45 seconds and back off for up to 72 hours.
Later signed events can still trigger a lookup. A late capture after expiry
enters the refund workflow. Automatic Razorpay refunds require the separate
RAZORPAY_REFUNDS_ENABLED switch. Keep it off for local development.

## Admin → Finance

The report uses payment creation dates and the selected venue scope. It separates
simulated, test, live and legacy records. Net captured subtracts completed refunds.
Fees and bank settlements are outside this report. It refreshes every 30 seconds.

* For overdue checks, inspect the worker, Beat and provider health.
* For a capture without confirmation, check the outbox, Kafka consumer,
  booking status and refund queue.
* For amount, mode, external refund or multiple capture alerts, compare the
  booking and provider records in the matching account before taking action.
* Refund review and failed refunds need operator attention. Never submit a new
  refund with a different key after an ambiguous response.

## Isolated Razorpay Test Checkout

Run the frontend at localhost:5173 with its default API URL. The test needs
Edge, backend dependencies and Razorpay test keys in backend/.env. Leave the
regular Docker stack in SIMULATED mode. The sandbox uses an in-memory database,
rejects non-test keys and disables outgoing refunds. Restart it for each test.

From the project root in PowerShell, set SANDBOX_PASSWORD to the same temporary
password in two terminals. In the first terminal run

    cd backend
    .\.venv\Scripts\python.exe -m scripts.razorpay_sandbox

In the second terminal run

    node frontend/sandbox.e2e.cjs --interactive

Without --interactive the test stops when the hosted checkout opens.
In interactive mode complete the ₹10 test flow using [Razorpay test payment
details](https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/).
The test waits for confirmation and checks that the ticket was issued.
Stop the sandbox with Ctrl+C and clear SANDBOX_PASSWORD from both terminals.
The separate [adminlab tests](admin.md) use asynchronous simulated payment,
interruption, recovery and ticket redemption.
