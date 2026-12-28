-- Expected totals for one fresh documented run. Run after outbox and cleanup settle.
SELECT status, count(*) FROM bookings GROUP BY status;
SELECT status, count(*) FROM payments GROUP BY status;
SELECT event_type, status, count(*) FROM outbox_events GROUP BY event_type,status;
SELECT status, count(*) FROM notification_service.deliveries GROUP BY status;

DO $$
BEGIN
  IF (SELECT count(*) FROM bookings WHERE status='CONFIRMED') <> 3
     OR (SELECT count(*) FROM payments WHERE status='SUCCESS') <> 3
     OR (SELECT count(*) FROM bookings WHERE status='EXPIRED') <> 1
     OR (SELECT count(*) FROM payments WHERE status='REFUNDED') <> 1
     OR (SELECT count(*) FROM outbox_events WHERE event_type='PAYMENT_REFUND_REQUIRED') <> 1
     OR (SELECT count(*) FROM show_seats WHERE status='BOOKED') <> 3
     OR (SELECT count(DISTINCT booking_id) FROM notification_service.deliveries WHERE status='SENT') <> 4
     OR (SELECT count(*) FROM notification_service.deliveries) <> 4
     OR EXISTS (SELECT 1 FROM outbox_events WHERE status <> 'PROCESSED')
     OR EXISTS (SELECT 1 FROM booking_items i JOIN bookings b ON b.id=i.booking_id
                WHERE b.status='CONFIRMED' GROUP BY i.show_seat_id HAVING count(*)>1)
     OR EXISTS (SELECT 1 FROM show_seats s WHERE s.status='HELD' AND NOT EXISTS (
                SELECT 1 FROM hold_items i JOIN seat_holds h ON h.id=i.hold_id
                WHERE i.show_seat_id=s.id AND h.status='ACTIVE' AND h.expires_at>now()))
  THEN
    RAISE EXCEPTION 'Recovery audit failed. Inspect pending events, holds, payments and deliveries.';
  END IF;
END $$;
