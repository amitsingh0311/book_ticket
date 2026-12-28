import { useState, useRef } from "react";
import { Link } from "react-router-dom";
import { Download, RefreshCw, MapPin, CalendarDays } from "lucide-react";
import { QRCodeCanvas } from "qrcode.react";
import { Poster } from "./Art";
import { refundLabel } from "./bookingState";
import type { Booking } from "./main";

function showtime(show: Booking["show"]) {
  return (
    new Date(show.starts_at).toLocaleString("en-IN", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: show.timezone,
    }) +
    " · " +
    show.timezone
  );
}
function group(b: Booking) {
  if (b.status === "CANCELLED") return "Cancelled";
  if (b.status === "PENDING_PAYMENT") return "Pending";
  if (b.status !== "CONFIRMED") return "Other";
  return Date.parse(b.show.ends_at) <= Date.now() ? "Completed" : "Upcoming";
}
function Pass({
  booking: b,
  seat,
}: {
  booking: Booking;
  seat: Booking["items"][number];
}) {
  const qr = useRef<HTMLCanvasElement>(null);
  const [error, setError] = useState(false);
  const code = seat.ticket_code!;
  const readable = code.toUpperCase().match(/.{4}/g)!.join(" ");
  async function download() {
    try {
      setError(false);
      const { jsPDF } = await import("jspdf");
      if (!qr.current) return;
      const doc = new jsPDF({ unit: "pt", format: [400, 610] });
      const page = document.createElement("canvas");
      page.width = 1200;
      page.height = 1830;
      const ctx = page.getContext("2d")!;
      ctx.scale(3, 3);
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, 400, 610);
      ctx.fillStyle = "#191831";
      ctx.fillRect(0, 0, 400, 134);
      function line(label: string, y: number, size: number, color = "#191831") {
        ctx.font = "600 " + size + "px Inter Variable, sans-serif";
        ctx.fillStyle = color;
        ctx.textAlign = "center";
        ctx.fillText(label, 200, y, 356);
      }
      line("Tonight   /   ADMIT ONE", 35, 14, "#c5beff");
      line(b.show.title, 75, 24, "white");
      line(showtime(b.show), 108, 14, "white");
      line(b.show.venue + " · " + b.show.city, 163, 16);
      line(b.show.address, 186, 12);
      line(b.show.auditorium + " · Seat " + seat.seat_label, 222, 20);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(qr.current, 83, 233, 234, 234);
      line(readable, 483, 12);
      line(b.booking_reference, 514, 14);
      line("Keep this code private. Valid for one entry only.", 554, 12);
      line("Entry opens one hour before showtime.", 575, 12);
      doc.addImage(page.toDataURL(), "PNG", 0, 0, 400, 610);
      doc.save(b.booking_reference + "-" + seat.seat_label + ".pdf");
    } catch {
      setError(true);
    }
  }
  return (
    <div className="pass">
      <strong>Seat {seat.seat_label}</strong>
      <QRCodeCanvas
        ref={qr}
        value={code}
        size={222}
        marginSize={4}
        level="M"
        title={"Entry code for seat " + seat.seat_label}
      />
      <code>{readable}</code>
      <button onClick={download}>
        <Download size={16} /> Download PDF
      </button>
      {error && (
        <p role="alert">Download failed. You can show this QR code at entry.</p>
      )}
    </div>
  );
}
export default function Wallet({
  bookings,
  id,
  busy,
  refresh,
  cancel,
}: {
  bookings: Booking[];
  id?: string;
  busy: boolean;
  refresh: () => void;
  cancel: (id: string) => void;
}) {
  const [tab, setTab] = useState("Upcoming");
  const items = bookings.filter((b) =>
    id ? b.booking_id === id : group(b) === tab,
  );
  return (
    <section className="wallet">
      {id && <Link to="/bookings">← All bookings</Link>}
      <div className="section-heading">
        <h1>{id ? "Booking details" : "My bookings"}</h1>
        <button className="ghost" onClick={refresh}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>
      {!id && (
        <div className="categories">
          {["Upcoming", "Pending", "Completed", "Cancelled", "Other"].map(
            (t) => (
              <button
                key={t}
                aria-pressed={t === tab}
                onClick={() => setTab(t)}
              >
                {t} · {bookings.filter((b) => group(b) === t).length}
              </button>
            ),
          )}
        </div>
      )}
      {!items.length && (
        <p className="empty-state">
          {id
            ? "Booking unavailable for this account."
            : "No bookings in this section."}{" "}
          <Link to="/">Explore events</Link>
        </p>
      )}
      {items.map((b) => (
        <article key={b.booking_id}>
          <div className="wallet-summary">
            <Poster url={b.show.poster_url} category={b.show.category} />
            <div>
              <p className="eyebrow">
                {b.status.replaceAll("_", " ")} · {b.booking_reference}
              </p>
              <h2>{b.show.title}</h2>
              <p>
                <CalendarDays size={16} />
                {showtime(b.show)}
              </p>
              <p>
                <MapPin size={16} />
                {b.show.venue}, {b.show.city} · {b.show.auditorium}
              </p>
              {id && <p>{b.show.address}</p>}
              <strong>
                {b.items.map((i) => i.seat_label).join(", ")} · ₹{b.amount}
                {b.coupon && (
                  <small>
                    {" "}
                    Saved &#8377;{b.discount} with {b.coupon}
                  </small>
                )}
              </strong>
            </div>
            {!id && (
              <Link className="signin" to={"/bookings/" + b.booking_id}>
                {group(b) === "Upcoming" ? "View tickets" : "View details"}
              </Link>
            )}
          </div>
          {b.status === "PENDING_PAYMENT" && (
            <div className="resume-order">
              {b.retry_until &&
              b.resume_hold_id &&
              Date.parse(b.retry_until) > Date.now() ? (
                <>
                  <p>
                    Seats held until{" "}
                    {new Date(b.retry_until).toLocaleTimeString()}. If you
                    already paid, refresh to check confirmation.
                  </p>
                  <button
                    disabled={busy}
                    onClick={() => {
                      sessionStorage.setItem("activeHold", b.resume_hold_id!);
                      window.location.assign("/events/" + b.show.event_id);
                    }}
                  >
                    Resume checkout
                  </button>
                </>
              ) : (
                <p>
                  Checking payment status. Refresh before trying another
                  payment.
                </p>
              )}
            </div>
          )}
          {["PAYMENT_FAILED", "EXPIRED"].includes(b.status) && (
            <p className="resume-order">
              This booking was not confirmed.{" "}
              <a href={"/events/" + b.show.event_id}>Choose another showtime</a>
            </p>
          )}
          {b.refunds?.map((r) => (
            <div className="refund-detail" key={r.payment_id}>
              <strong>
                {r.simulated ? "Test refund" : "Refund"} · {r.currency}{" "}
                {r.amount}
              </strong>{" "}
              {refundLabel(r.status)} {r.reference && " · " + r.reference}
            </div>
          ))}
          {id && group(b) === "Upcoming" && (
            <>
              <p className="muted">
                Entry opens one hour before showtime. Keep your codes private.
                Each seat allows one entry.
              </p>
              <div className="passes">
                {b.items.map((s) =>
                  s.ticket_code ? (
                    <Pass booking={b} seat={s} key={s.seat_label} />
                  ) : (
                    <div key={s.seat_label} className="pass">
                      Seat {s.seat_label} ·{" "}
                      {s.admitted_at ? "Checked in" : "Unavailable"}
                    </div>
                  ),
                )}
              </div>
            </>
          )}
          {id && b.cancellable && (
            <button
              className="text-button"
              disabled={busy}
              onClick={() => {
                if (
                  confirm(
                    "Cancel all seats on this booking and request a refund?",
                  )
                )
                  cancel(b.booking_id);
              }}
            >
              Cancel booking
            </button>
          )}
        </article>
      ))}
    </section>
  );
}
