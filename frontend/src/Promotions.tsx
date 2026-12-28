import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { BadgePercent, Plus } from "lucide-react";
type Row = Record<string, any>;
type Offer = {
  id: number;
  code: string;
  venue_id: number;
  event_id: number | null;
  kind: string;
  value: string;
  minimum: string;
  first_only: boolean;
  discoverable: boolean;
  expires_at: string;
  active: boolean;
  used: number;
  max_uses: number;
  sales: { mode: string; orders: number; savings: string; net: string }[];
};
const money = (v: string) =>
  Number(v).toLocaleString("en-IN", { style: "currency", currency: "INR" });
export default function Promotions({
  venue,
  venues,
  events,
}: {
  venue: string;
  venues: Row[];
  events: Row[];
}) {
  const [open, setOpen] = useState(false),
    [target, setTarget] = useState(venue),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const list = useQuery({
    queryKey: ["promotions", venue],
    queryFn: () =>
      api<{ items: Offer[] }>(
        "/admin/promotions" + (venue ? "?venue_id=" + venue : ""),
      ),
    refetchInterval: 30000,
  });
  async function save(payload: object, id?: number) {
    setBusy(true);
    setError("");
    try {
      await api("/admin/promotions" + (id ? "/" + id : ""), {
        method: id ? "PATCH" : "POST",
        body: JSON.stringify(payload),
      });
      setOpen(false);
      await list.refetch();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="campaigns">
      <div className="campaign-head">
        <div>
          <h1>Promotions</h1>
          <p>Manage venue offers and track lifetime sales by payment mode.</p>
        </div>
        <button
          disabled={busy}
          onClick={() => {
            setOpen(!open);
            setTarget(venue);
            setError("");
          }}
        >
          {open ? (
            "Close"
          ) : (
            <>
              <Plus size={16} /> New promotion
            </>
          )}
        </button>
      </div>
      {open && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const data = new FormData(e.currentTarget);
            void save({
              ...Object.fromEntries(data),
              code: String(data.get("code")).trim().toUpperCase(),
              venue_id: Number(target),
              event_id: Number(data.get("event_id")) || null,
              first_only: data.has("first_only"),
              discoverable: data.has("discoverable"),
              expires_at: new Date(
                String(data.get("expires_at")),
              ).toISOString(),
            });
          }}
        >
          <label>
            Promo code
            <input
              required
              name="code"
              placeholder="WEEKEND20"
              pattern="[A-Za-z0-9][A-Za-z0-9_\x2D]{2,23}"
              minLength={3}
              maxLength={24}
            />
          </label>
          <label>
            Offer venue
            <select
              required
              value={target}
              onChange={(e) => setTarget(e.target.value)}
            >
              <option value="">Choose venue</option>
              {venues
                .filter((v) => !venue || String(v.id) === venue)
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Eligible event
            <select key={target} name="event_id">
              <option value="">All events at venue</option>
              {events
                .filter((v) => !v.venue_id || String(v.venue_id) === target)
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.title}
                  </option>
                ))}
            </select>
          </label>
          <label>
            Discount type
            <select name="kind">
              <option value="PERCENT">Percentage (%)</option>
              <option value="FIXED">Fixed amount (INR)</option>
            </select>
          </label>
          <label>
            Discount value
            <input required type="number" step=".01" min=".01" name="value" />
          </label>
          <label>
            Minimum order (INR)
            <input
              required
              type="number"
              min="0"
              step=".01"
              defaultValue="0"
              name="minimum"
            />
          </label>
          <label>
            Total uses
            <input
              required
              type="number"
              min="1"
              max="1000000"
              defaultValue="100"
              name="max_uses"
            />
          </label>
          <label>
            Expires (local time)
            <input required type="datetime-local" name="expires_at" />
          </label>
          <label>
            <span>
              <input type="checkbox" name="first_only" /> First booking only
            </span>
          </label>
          <label>
            <span>
              <input type="checkbox" name="discoverable" /> Show in customer
              offers
            </span>
          </label>
          <button disabled={busy}>Publish promotion</button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {list.isError && <p role="alert">Could not load promotions.</p>}
      {list.isLoading && <p>Loading promotions...</p>}
      {list.data?.items.length === 0 && (
        <article>
          <BadgePercent />
          <h2>Create your first offer</h2>
          <p>
            Publish a code, then share it with customers to apply after
            reserving seats.
          </p>
        </article>
      )}
      {list.data?.items.map((o) => {
        const expiry = new Date(o.expires_at),
          expired = expiry.getTime() <= Date.now();
        return (
          <article key={o.id}>
            <div className="campaign-head">
              <div>
                <small>
                  {expired
                    ? "Expired"
                    : !o.active
                      ? "Paused"
                      : o.used >= o.max_uses
                        ? "Limit reached"
                        : "Active"}{" "}
                  &middot; {venues.find((v) => v.id === o.venue_id)?.name}
                </small>
                <h2>
                  {o.code} &middot;{" "}
                  {o.kind === "FIXED" ? money(o.value) : Number(o.value) + "%"}{" "}
                  off
                </h2>
              </div>
              {!expired && (
                <button
                  className="light"
                  disabled={busy || open}
                  onClick={() => void save({ active: !o.active }, o.id)}
                >
                  {o.active ? "Pause" : "Resume"}
                </button>
              )}
            </div>
            <p>
              {o.discoverable ? "Listed" : "Private"} &middot;{" "}
              {o.event_id
                ? events.find((e) => e.id === o.event_id)?.title ||
                  "Event " + o.event_id
                : "All events"}{" "}
              &middot; {o.first_only ? "First booking" : "All customers"}{" "}
              &middot; Minimum {money(o.minimum)}
            </p>
            <p>
              {o.used} / {o.max_uses} uses including pending checkouts &middot;
              Ends {expiry.toLocaleString()}
            </p>
            {!o.sales.length && <small>No paid bookings yet</small>}
            {o.sales.map((s) => (
              <div className="campaign-results" key={s.mode}>
                <strong>{s.mode}</strong>
                <span>{s.orders} paid bookings</span>
                <span>{money(s.savings)} discounts issued</span>
                <b>{money(s.net)} net sales</b>
              </div>
            ))}
          </article>
        );
      })}
    </section>
  );
}
