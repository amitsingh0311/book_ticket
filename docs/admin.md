# Admin workspace

Open http://localhost:5173/admin/login. Use the same email and password as
your verified customer account. The workspace includes a link back to the
customer site. The customer header also links to the workspace for staff.

## Upgrade and first sign-in

Run from the repository root in PowerShell. Back up PostgreSQL first.
Stop the old application services during the role migration. Keep the volumes.

    docker compose --env-file backend/.env -f docker-compose.local.yml stop
    docker compose --env-file backend/.env -f docker-compose.local.yml build
    docker compose --env-file backend/.env -f docker-compose.local.yml up -d --wait postgres
    docker compose --env-file backend/.env -f docker-compose.local.yml run --rm --no-deps api alembic upgrade head
    docker compose --env-file backend/.env -f docker-compose.local.yml up -d --wait
    cd frontend
    npm ci
    npm run dev

Revision 0013 converts existing ADMIN users to SUPER_ADMIN and preserves
existing events as global. Rebuild Catalog and the gateway together to
ensure both register the new endpoints. Downgrading removes assignments
and audit records and converts venue admins to customers. Back up first.

For a new super admin, register a named customer at http://localhost:5173
and complete password setup through http://localhost:8025. In another
PowerShell window at the repository root replace the sample email and run

    Get-Content backend/scripts/promote_admin.py -Raw | docker exec -i ticket-booking-api python - you@example.com

Only an operator should run this command. Sign out and log in again.
Public registration always creates customers.

## Publish a bookable event

1. As super admin, add a venue with a valid IANA timezone such as Asia/Kolkata.
2. Open Administrators, enter the verified staff email, select venues and confirm.
   Editing replaces assignments. Revoking removes all access. The existing
   customer account and its bookings remain intact.
3. As venue admin, add a screen, enter unique rows and seats per row and
   review capacity. Save the screen, then select Edit to design its seating layout.
4. Choose a global event or create an event for an assigned venue. Only super
   admins can create and edit global events. A venue event can only be shown
   at its owning venue. Optional poster links use an external HTTP(S) URL.
5. Open Shows. Select venue, screen and event before choosing the start time.
   Review the end time, booking window and positive INR price. Publish and
   refresh the customer catalogue. The end of one show can start the next.
6. The portal blocks scheduling conflicts. An upcoming show with no sales,
   pending bookings or held seats can be edited or cancelled. Cancel all
   upcoming shows before deactivating an event.

## Seat layouts and tier prices

Revision 0015 preserves the category and price of every existing show seat.
Open Screens, edit a saved screen and select Standard, Silver, Gold, Platinum
or Recliner. Click a seat or the row label. Accessible flags a seat independently
of its price. Block / unblock keeps positions visible and removes blocked seats
from sale and occupancy calculations. Aisle after adds spacing after a seat or,
using a column number, across every row. Reset changes discards the draft.
Save changes commits the edits together.

Publishing a show copies this layout. Editing the screen later only affects
new shows. On Shows, enter the base price and optional prices for the other
tiers in that screen. One ₹250 Standard seat and one ₹375.50 Gold seat total
₹625.50. The server checks the displayed total again before reserving.
If prices changed, review the refreshed map. Show prices can only be edited
before holds, pending bookings or sales.

The screen seat endpoint accepts a PATCH with a changes array containing
seat_id and any of category, accessible, active and aisle_after. Include
the original seat record to reject stale edits. The show endpoint accepts
tier_prices keyed by uppercase tier names with INR decimal strings.
The seat map exposes BLOCKED alongside AVAILABLE, HELD and BOOKED.

## Customer engagement

After migration 0019, signed-in customers can select **Save event** on an
event page. **For you** at `/for-you` includes an inbox, saved events,
available offers and preferences. Each account has its own list and read state.

The inbox shows recent booking updates and reminders during the 24 hours
before a confirmed show. It refreshes on focus and every minute while open.
Cancelled shows lose their reminders. **Add to calendar** downloads an ICS
file with a one-hour alert. Imported calendar entries are snapshots, so
customers should remove them if plans change.

Reminders and recommendations default to on. Offer alerts default to off.
Preferences apply in the app only and leave transactional email unchanged.
Recommendations prioritise categories from saved events and recent or upcoming
confirmed bookings. They exclude saved events and upcoming bookings, then
fill remaining places with events opening soonest by show time. Availability
and promotion limits are rechecked during checkout.

## Promotions

After migration 0018, open `/admin/promotions` and choose **New promotion**.
Choose one assigned venue and optionally one event. Codes are unique per venue.
Use 3–24 letters, digits, underscores or hyphens, starting with a letter or digit.
Publish a fixed INR or percentage discount with a minimum subtotal, total usage
limit and expiry in your browser's local time. Share the code with customers.
Select **Show in customer offers** when publishing to list a code in
**For you → Offers**. Existing codes and new codes without this selection
remain private. Public offers require a matching show open for booking.
The customer can copy the code and apply it during review.
To change terms or visibility, pause the campaign and publish a new code.

Customers apply one code after **Reserve and review**. A preview reserves no
capacity. Checkout rechecks the offer and locks the amount for payment retries.
At least ₹1 must remain payable. Discounts are allocated across seats to the
paise. Refunds use the discounted amount.

First-booking eligibility is account-wide across venues. Confirmed bookings,
including later cancellations, and pending bookings with active, unexpired
holds count towards eligibility and usage. Failed and expired checkouts release
capacity. Pausing stops new redemptions and preserves existing checkout totals.
All payment modes share the usage limit. Lifetime results separate modes,
count discounts at purchase and deduct completed refunds from net sales.

## Business analytics

After migration 0017, open `/admin/analytics`. Super admins can filter across venues. Venue admins see only assigned venues. CSV, Excel and PDF downloads use the current report filters.

Choose 1–366 inclusive days in IST. Auto selects the first mode with sales in the range, in order of Live, Test, Simulated and Legacy. It defaults to Live if none qualify. Select a specific mode for consistent comparisons across dates.

Sales follow the original payment date for confirmed bookings. Completed refunds reduce the original period’s net sales, so historical totals can change. Comparisons use the preceding period of equal length. Seat occupancy includes all payment modes for shows starting in the period and excludes blocked seats. Screen utilization divides scheduled hours inside the period by full calendar hours.

Under Theatres, use Add cost to record a show’s total cost in INR. The estimate subtracts that shared cost from lifetime net sales for the selected mode. Include any fees in the cost. Missing costs leave profit unknown. Cost changes are audited.

## Permissions and reporting

Both staff roles retain customer access. Venue administrators see only their
assigned venues plus the global event catalogue. Super admins control staff
assignments and venue creation. Booking, payment and refund screens are read-only.
Audit records include actor, action, entity, venue, timestamp and change values.
Operational reports mask customer email. The administrative lists filter and
paginate locally after server-side venue and date restrictions.

Overview uses an inclusive IST date range. Gross counts successful charges,
including those later refunded, by payment creation time. Refunds use the most
recent payment update. Net subtracts completed refunds. Booking counts and
ticket rankings use currently confirmed bookings by creation time. Occupancy
uses booked seats divided by inventory of scheduled shows starting in range.
Upcoming shows are independent of that date window. Simulated activity is
included. Figures are operational indicators, not settlement reports.

## API

All paths start with /api/v1/admin. GET events, venues, auditoriums and shows
supports lists and single IDs. POST creates records. PATCH updates one ID.
DELETE events/{id} deactivates an event. POST shows/{id}/cancel cancels an
eligible show. GET and PATCH auditoriums/{id}/seats handle physical seats.

GET dashboard, bookings, payments and refunds support venue_id, event_id and
ISO timestamps from (inclusive) and to (exclusive). GET audit-logs supports
venue_id. GET and POST administrators list assignments and grant access by
email and venue_ids. PATCH administrators/{user_id} replaces venue_ids.
DELETE administrators/{user_id} revokes access. GET /api/v1/users/me includes
the role and assigned venue_ids. A super admin has global access without
assignments. All writes require the authenticated user's current database role.

## Disposable browser verification

Use an empty adminlab project, Docker Desktop, Microsoft Edge and Vite on
localhost:5173 using the default API base. The test redirects gateway requests
to localhost:15150 and simulates payment. Stop removes adminlab volumes.

    $env:ADMINLAB_PASSWORD = [guid]::NewGuid().ToString()
    ./load-tests/phase7-stack.ps1 Start -Project adminlab
    node frontend/admin.e2e.cjs
    if ($LASTEXITCODE -eq 0) { node frontend/analytics.e2e.cjs }
    # Allow the login rate limit to reset before the customer checks.
    if ($LASTEXITCODE -eq 0) { Start-Sleep -Seconds 60 }
    if ($LASTEXITCODE -eq 0) { node frontend/customer.e2e.cjs }
    ./load-tests/phase7-stack.ps1 Stop -Project adminlab
    Remove-Item Env:ADMINLAB_PASSWORD

## Digital tickets and venue entry

Revision 0014 adds a ticket code and admission time and actor to each booking
item. Deploy the migration before starting the upgraded application services.
The migration fills codes for active seats on confirmed, unexpired shows.
Reverting the migration removes issued codes and is blocked once admissions exist.

Customers sign in at /bookings. The confirmation email links to /bookings/<booking_id>
and requires the account that bought the seats. Set FRONTEND_URL for the
notification service to the customer site origin when deploying outside localhost.
Emails contain a link, never a ticket credential. Existing bookings appear in
the wallet without sending additional emails. Download one PDF per seat.
Anyone holding a copy of the code can present it first. Keep QR images, PDFs
and manual codes private. Treat booking responses and database backups as sensitive.

Staff open /admin/check-in and choose the venue and show. Review the show
before scanning. A successful scan or manual submission immediately admits
one guest. Entry opens 60 minutes before the scheduled start and closes at
the scheduled end. Camera access requires HTTPS or localhost and browser
permission. Frames are decoded locally. Enter the printed code if the camera
is unavailable. Both methods require network access to validate admission.

GET /api/v1/admin/check-in/<show_id> returns attendance and the ten most
recent admissions. The page refreshes every five seconds. POST to the same
path with a JSON code field validates the assigned venue, show, ticket,
payment and entry window. The booking row lock serializes scans against
other scans and cancellation. A successful scan and ticket.admit audit entry
commit together. Subsequent uses return 409. If the connection drops during
a scan, check the recent entries before admitting anyone. Full cancellation
is unavailable after the first guest checks in.

The disposable browser test above uses the customer's QR as a synthetic
camera feed, checks the downloaded PDF header, and verifies that typing the
same code again is rejected. To test a physical camera, schedule a show
30 to 45 minutes ahead, complete a simulated booking and show the ticket
from another device to the scanner. Use separate browser profiles for
customer and staff sessions.
