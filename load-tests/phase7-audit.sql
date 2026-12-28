-- Run after the outbox drains and holds have had time to expire.
SELECT show_id, status, count(*) FROM show_seats GROUP BY show_id,status ORDER BY 1,2;
SELECT show_id, status, count(*) FROM bookings GROUP BY show_id,status ORDER BY 1,2;
SELECT status,count(*) FROM payments GROUP BY status;
SELECT status,count(*) FROM outbox_events GROUP BY status;
WITH held AS (
  SELECT hi.show_seat_id, count(*) AS n
  FROM hold_items hi JOIN seat_holds h ON hi.hold_id=h.id
  WHERE h.status='ACTIVE' AND h.expires_at>now() GROUP BY 1
), sold AS (
  SELECT bi.show_seat_id, count(*) AS n
  FROM booking_items bi JOIN bookings b ON b.id=bi.booking_id
  WHERE b.status='CONFIRMED' AND bi.is_active GROUP BY 1
)
SELECT count(*) AS mismatched_inventory FROM show_seats s
LEFT JOIN held h ON h.show_seat_id=s.id
LEFT JOIN sold b ON b.show_seat_id=s.id
WHERE coalesce(h.n,0) <> (s.status='HELD')::int
   OR coalesce(b.n,0) <> (s.status='BOOKED')::int;
SELECT count(*) AS payment_mismatches FROM (
  SELECT b.id FROM bookings b LEFT JOIN payments p ON p.booking_id=b.id
  GROUP BY b.id,b.status
  HAVING count(*) FILTER (WHERE p.status='SUCCESS') <> (b.status='CONFIRMED')::int
) m;
