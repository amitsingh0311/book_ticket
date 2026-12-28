import { useState, useEffect, useRef, useCallback } from "react";
import {
  Heart,
  Bell,
  Settings2,
  TicketPercent,
  CalendarPlus,
  ArrowUpRight,
} from "lucide-react";
import { api } from "./api";
import { Poster } from "./Art";
import { calendar } from "./calendar";
import "./forYou.css";
type Item = {
  id: number;
  title: string;
  category: string;
  language: string;
  poster_url?: string;
  status: string;
  matched?: boolean;
};
type Notice = {
  key: string;
  label: string;
  title: string;
  read: boolean;
  booking_id?: string;
  venue: string;
  starts_at?: string;
  ends_at?: string;
  offer_id?: number;
};
type Offer = {
  id: number;
  code: string;
  venue: string;
  city: string;
  event_id: number | null;
  example: number;
  title: string;
  minimum: string;
  value: string;
  kind: string;
  expires_at: string;
  first_only: boolean;
};
const options = {
  reminders: [
    "Show reminders",
    "See a reminder here in the 24 hours before a confirmed show.",
  ],
  recommendations: [
    "Personalised picks",
    "Use your saves and recent bookings to suggest similar events.",
  ],
  offer_alerts: ["Offer alerts", "Include available promotions in your inbox."],
};
type Preferences = Record<keyof typeof options, boolean>;
type Feed = {
  saved: Item[];
  picks: Item[];
  notices: Notice[];
  offers: Offer[];
  preferences: Preferences;
};
type Change = Partial<Preferences> & { seen?: string[] };
export function useFeed(enabled: boolean, page: boolean, booking?: string) {
  const [data, setData] = useState<Feed>(),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const request = useRef(0);
  const refresh = useCallback(async () => {
    const n = ++request.current;
    try {
      const result = await api<Feed>("/me/feed");
      if (n === request.current) {
        setData(result);
        setError("");
      }
    } catch (e) {
      if (n === request.current) setError((e as Error).message);
    }
  }, []);
  useEffect(() => {
    if (!enabled) {
      setData(undefined);
      setError("");
      return;
    }
    void refresh();
    const visible = () => {
      if (!document.hidden) void refresh();
    };
    const timer = page ? window.setInterval(visible, 60000) : undefined;
    window.addEventListener("focus", visible);
    return () => {
      request.current++;
      window.clearInterval(timer);
      window.removeEventListener("focus", visible);
    };
  }, [enabled, page, booking, refresh]);
  async function mutate(path: string, method: string, changes?: Change) {
    if (busy) return;
    setBusy(true);
    setError("");
    if (data && changes && !changes.seen) {
      request.current++;
      setData({ ...data, preferences: { ...data.preferences, ...changes } });
    }
    try {
      await api(path, {
        method,
        body: changes ? JSON.stringify(changes) : undefined,
      });
      await refresh();
    } catch (e) {
      if (data && changes && !changes.seen) setData(data);
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const save = (id: number, on: boolean) =>
    mutate("/me/saved/" + id, on ? "PUT" : "DELETE");
  const update = (change: Change) => mutate("/me/inbox", "PATCH", change);
  return {
    data,
    busy,
    error,
    save,
    update,
    refresh,
    unread: data?.notices.filter((n) => !n.read).length ?? 0,
  };
}
type State = ReturnType<typeof useFeed>;
export function SaveEvent({ id, state }: { id: number; state: State }) {
  const saved = state.data?.saved.some((e) => e.id === id);
  return (
    <button
      className="keep-event"
      disabled={state.busy || !state.data}
      aria-pressed={!!saved}
      onClick={() => void state.save(id, !saved)}
    >
      <Heart size={17} fill={saved ? "currentColor" : "none"} />
      {saved ? "Saved" : "Save event"}
    </button>
  );
}
const time = (value: string) =>
  new Date(value).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
export function ForYou({ state }: { state: State }) {
  const { data, busy, error, update, unread } = state;
  const [copied, setCopied] = useState("");
  const [tab, setTab] = useState("Inbox");
  function cards(items: Item[]) {
    return (
      <div className="my-grid">
        {items.map((e) => (
          <article key={e.id}>
            {e.status === "ACTIVE" ? (
              <a href={"/events/" + e.id}>
                <Poster category={e.category} url={e.poster_url} />
                <h3>{e.title}</h3>
                <p>
                  {e.category} &middot; {e.language}
                </p>
              </a>
            ) : (
              <p>{e.title} is unavailable</p>
            )}
            {e.matched && <small>Similar to your saves or bookings</small>}
            <SaveEvent id={e.id} state={state} />
          </article>
        ))}
      </div>
    );
  }
  return (
    <section className="personal">
      <div className="personal-title">
        <div>
          <small>YOUR ACCOUNT</small>
          <h1>For you</h1>
        </div>
        <button
          aria-label="Preferences"
          className="keep-event"
          onClick={() => setTab("Preferences")}
        >
          <Settings2 size={17} /> Preferences
        </button>
      </div>
      {error && (
        <p role="alert">
          {error} <button onClick={() => void state.refresh()}>Retry</button>
        </p>
      )}
      {!data && !error && <p>Opening your inbox...</p>}
      {data && (
        <>
          <nav aria-label="For you">
            {(
              [
                ["Inbox", Bell, unread],
                ["Saved", Heart, data.saved.length],
                ["Offers", TicketPercent, data.offers.length],
              ] as const
            ).map(([label, Icon, count]) => {
              return (
                <button
                  key={String(label)}
                  aria-pressed={tab === label}
                  onClick={() => setTab(String(label))}
                >
                  <Icon size={16} />
                  {String(label)} {Number(count) > 0 && <b>{Number(count)}</b>}
                </button>
              );
            })}
          </nav>
          {tab === "Preferences" && (
            <article className="pref-box">
              <h2>Preferences</h2>
              <p>
                These controls apply inside Tonight. Booking updates stay on.
                Email delivery is unchanged.
              </p>
              {(Object.keys(options) as (keyof Preferences)[]).map((k) => (
                <label key={k}>
                  <span>
                    <b>{options[k][0]}</b>
                    <p>{options[k][1]}</p>
                  </span>
                  <input
                    type="checkbox"
                    checked={data.preferences[k]}
                    disabled={busy}
                    onChange={(e) => void update({ [k]: e.target.checked })}
                  />
                </label>
              ))}
            </article>
          )}
          {tab === "Inbox" && (
            <>
              {unread > 0 && (
                <button
                  className="mark-seen"
                  disabled={busy}
                  onClick={() =>
                    void update({ seen: data.notices.map((n) => n.key) })
                  }
                >
                  Mark all as read
                </button>
              )}
              {!data.notices.length && (
                <div className="empty-me">
                  <Bell />
                  <h2>You&rsquo;re all caught up</h2>
                  <p>
                    Booking updates and upcoming show reminders appear here.
                  </p>
                </div>
              )}
              {data.notices.map((n) => (
                <article
                  key={n.key}
                  className={"notice-row" + (n.read ? "" : " fresh")}
                >
                  <div>
                    <small>{n.label}</small>
                    <h3>{n.title}</h3>
                    <p>
                      {n.venue}
                      {n.starts_at && " / " + time(n.starts_at)}
                    </p>
                  </div>
                  <div className="notice-actions">
                    {!n.read && (
                      <button
                        disabled={busy}
                        onClick={() => void update({ seen: [n.key] })}
                      >
                        Mark read
                      </button>
                    )}
                    {n.booking_id &&
                      n.starts_at &&
                      n.ends_at &&
                      n.label === "Starting soon" && (
                        <a
                          download="tonight.ics"
                          href={
                            "data:text/calendar;charset=utf-8," +
                            encodeURIComponent(
                              calendar(
                                n.booking_id,
                                n.title,
                                n.venue,
                                n.starts_at,
                                n.ends_at,
                              ),
                            )
                          }
                        >
                          <CalendarPlus size={16} />
                          Add to calendar
                        </a>
                      )}
                    {n.booking_id ? (
                      <a href={"/bookings/" + n.booking_id}>
                        View booking <ArrowUpRight size={16} />
                      </a>
                    ) : (
                      <button onClick={() => setTab("Offers")}>
                        View offers
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </>
          )}
          {tab === "Saved" &&
            (!data.saved.length ? (
              <div className="empty-me">
                <Heart />
                <h2>Save a plan for later</h2>
                <p>Choose Save event on an event page to keep it here.</p>
                <a href="/#explore">Explore events</a>
              </div>
            ) : (
              cards(data.saved)
            ))}
          {tab === "Offers" &&
            (!data.offers.length ? (
              <div className="empty-me">
                <TicketPercent />
                <h2>No offers available right now</h2>
                <p>Check back for new venue offers.</p>
              </div>
            ) : (
              <div className="deal-grid">
                {data.offers.map((o) => (
                  <article key={o.id}>
                    <small>
                      {o.venue} &middot; {o.city}
                    </small>
                    <h2>
                      {o.kind === "FIXED"
                        ? "INR " + o.value
                        : Number(o.value) + "%"}{" "}
                      off
                    </h2>
                    <p>
                      {o.event_id ? o.title : "All events at this venue"}
                      {o.first_only ? " / First booking only" : ""}
                    </p>
                    <p>
                      Minimum INR {o.minimum} &middot; Ends {time(o.expires_at)}
                    </p>
                    <button
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(o.code);
                          setCopied(o.code);
                        } catch {
                          setCopied("manual");
                        }
                      }}
                    >
                      {o.code} &middot;{" "}
                      {copied === o.code ? "Copied" : "Copy code"}
                    </button>
                    {copied === "manual" && (
                      <p>Select the code and copy it manually.</p>
                    )}
                    <a href={"/events/" + o.example}>
                      See {o.title} <ArrowUpRight size={16} />
                    </a>
                  </article>
                ))}
              </div>
            ))}
          {tab !== "Preferences" && data.picks.length > 0 && (
            <section className="pick-list">
              <h2>
                {data.picks.some((e) => e.matched)
                  ? "Based on your interests"
                  : "Coming up"}
              </h2>
              {cards(data.picks)}
            </section>
          )}
        </>
      )}
    </section>
  );
}
