import { lazy, Suspense } from "react";
const Promotions = lazy(() => import("./Promotions"));
import { BadgePercent, ChartNoAxesCombined } from "lucide-react";
const Analytics = lazy(() => import("./Analytics"));
import Finance from "./Finance";
import { LayoutEditor, tierName, type Chair, type Change } from "./Seats";
import Gate from "./Gate";
import { ScanLine } from "lucide-react";
import { Brand, Poster } from "./Art";
import {
  LayoutDashboard,
  CalendarDays,
  Building2,
  Monitor,
  Clapperboard,
  Ticket,
  Wallet,
  Undo2,
  Users,
  History,
  LogOut,
  ArrowUpRight,
  RefreshCw,
  IndianRupee,
  ChartPie,
  Clock,
  TriangleAlert,
  Receipt,
  Menu,
  X,
} from "lucide-react";
import { useState, useEffect, FormEvent } from "react";
import { Link, useLocation, Navigate } from "react-router-dom";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  ResponsiveContainer,
  LineChart,
  CartesianGrid,
  Line,
  XAxis,
  YAxis,
  Tooltip,
} from "recharts";
import { api } from "./api";
import "./admin.css";

type Row = Record<string, any>;
const sections: Record<string, string> = {
  dashboard: "Overview",
  analytics: "Analytics",
  promotions: "Promotions",
  "check-in": "Check-in",
  events: "Events",
  venues: "Venues",
  auditoriums: "Screens",
  shows: "Shows",
  bookings: "Bookings",
  finance: "Finance",
  payments: "Payments",
  refunds: "Refunds",
  administrators: "Administrators",
  "audit-logs": "Audit log",
};
const icons: Record<string, typeof Ticket> = {
  dashboard: LayoutDashboard,
  analytics: ChartNoAxesCombined,
  promotions: BadgePercent,
  "check-in": ScanLine,
  events: CalendarDays,
  venues: Building2,
  auditoriums: Monitor,
  shows: Clapperboard,
  bookings: Ticket,
  finance: IndianRupee,
  payments: Wallet,
  refunds: Undo2,
  administrators: Users,
  "audit-logs": History,
  gross: IndianRupee,
  net: Receipt,
  refunded: Undo2,
  tickets: Ticket,
  occupancy: ChartPie,
  pending: Clock,
  failed: TriangleAlert,
};
function Icon({ name }: { name: string }) {
  const Glyph = icons[name] || Ticket;
  return <Glyph size={18} strokeWidth={1.8} />;
}
const names: Record<string, string> = {
  events: "event",
  venues: "venue",
  auditoriums: "screen",
  shows: "show",
  administrators: "administrator",
};
const money = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
});
function local(date: Date, zone: string) {
  const fields = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: zone,
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(date)
      .map((p) => [p.type, p.value]),
  );
  return (
    fields.year +
    "-" +
    fields.month +
    "-" +
    fields.day +
    "T" +
    fields.hour +
    ":" +
    fields.minute
  );
}
function instant(value: string, zone: string) {
  const target = Date.parse(value + "Z");
  let ms = target;
  for (let i = 0; i < 3; i++)
    ms += target - Date.parse(local(new Date(ms), zone) + "Z");
  if (local(new Date(ms), zone) !== value) throw Error("Invalid local time");
  return new Date(ms);
}
function loginOut() {
  localStorage.removeItem("access_token");
  localStorage.removeItem("refresh_token");
  sessionStorage.removeItem("activeHold");
  location.assign("/admin/login");
}
function Login() {
  const [error, set] = useState("");
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    try {
      const result = await api<Row>("/auth/login", {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(new FormData(e.currentTarget))),
      });
      if (!["SUPER_ADMIN", "VENUE_ADMIN"].includes(result.user.role))
        throw Error("This account has no administrator access.");
      localStorage.setItem("access_token", result.access_token);
      localStorage.setItem("refresh_token", result.refresh_token);
      sessionStorage.removeItem("activeHold");
      location.assign("/admin");
    } catch (err) {
      set((err as Error).message);
    }
  }
  return (
    <div className="ops solo">
      <form onSubmit={submit}>
        <Brand />
        <h1>Staff sign in</h1>
        <label>
          Email
          <input type="email" name="email" required />
        </label>
        <label>
          Password
          <input type="password" name="password" required />
        </label>
        <button>Sign in</button>
        <p role="alert">{error}</p>
        <a href="/">Customer view</a>
      </form>
    </div>
  );
}
export default function Admin() {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  );
  return (
    <QueryClientProvider client={client}>
      <Portal />
    </QueryClientProvider>
  );
}
function Portal() {
  const path = useLocation().pathname.split("/")[2] || "dashboard";
  const user = useQuery({
    queryKey: ["me"],
    queryFn: async () => (await api<Row>("/users/me")).user,
    enabled: !!localStorage.getItem("access_token") && path !== "login",
  });
  useEffect(() => {
    if (path === "login") return;
    window.addEventListener("auth:expired", loginOut);
    return () => window.removeEventListener("auth:expired", loginOut);
  }, [path]);
  if (path === "login") return <Login />;
  if (user.isLoading) return <p>Opening workspace…</p>;
  if (!user.data || !["SUPER_ADMIN", "VENUE_ADMIN"].includes(user.data.role))
    return <Navigate to="/admin/login" replace />;
  const root = user.data.role === "SUPER_ADMIN";
  if (!Object.hasOwn(sections, path) || (!root && path === "administrators"))
    return <Navigate to="/admin" replace />;
  return <Workspace root={root} page={path} user={user.data} />;
}
function useList(kind: string, query = "") {
  return useQuery<Row[]>({
    queryKey: ["admin", kind, query],
    queryFn: async () => (await api<Row>("/admin/" + kind + query)).items,
  });
}
function Workspace({
  root,
  page,
  user,
}: {
  root: boolean;
  page: string;
  user: Row;
}) {
  const venues = useList("venues"),
    rooms = useList("auditoriums"),
    events = useList("events");
  const [venue, V] = useState(""),
    [message, M] = useState("");
  const [open, setOpen] = useState(false);
  const options = venues.data || [];
  const ctx = {
    venues: options,
    rooms: rooms.data || [],
    events: events.data || [],
    venue,
    root,
  };
  return (
    <div className="ops">
      <aside className={open ? "expanded" : ""}>
        <div className="rail-head">
          <Brand />
          <button
            className="menu"
            aria-label="Toggle navigation"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? <X /> : <Menu />}
          </button>
        </div>
        <nav>
          {Object.entries(sections)
            .filter(([key]) => root || key !== "administrators")
            .map(([key, label]) => (
              <Link
                key={key}
                className={page === key ? "chosen" : ""}
                to={"/admin/" + key}
                aria-current={page === key ? "page" : undefined}
                onClick={() => {
                  M("");
                  setOpen(false);
                }}
              >
                <Icon name={key} />
                {label}
              </Link>
            ))}
        </nav>
        <a href="/" className="store">
          <ArrowUpRight size={18} />
          Customer view
        </a>
        <button onClick={loginOut}>
          <LogOut size={17} />
          Sign out
        </button>
      </aside>
      <main>
        <header>
          <div className="profile">
            <b>{user.full_name?.slice(0, 1)}</b>
            <div>
              <strong>{user.full_name}</strong>
              <small>{root ? "Super admin" : "Venue admin"}</small>
            </div>
          </div>
          <select
            aria-label="Filter by venue"
            value={venue}
            onChange={(e) => V(e.target.value)}
          >
            <option value="">All assigned venues</option>
            {options.map((v) => (
              <option key={v.id} value={v.id}>
                {v.name} · {v.city}
              </option>
            ))}
          </select>
        </header>
        {message && <p role="status">{message}</p>}
        {[venues, rooms, events].some((q) => q.isError) ? (
          <p role="alert">
            Could not load the catalogue. Refresh or check your access.
          </p>
        ) : page === "promotions" ? (
          <Suspense fallback={<p>Loading promotions...</p>}>
              <Promotions key={venue} {...ctx} />
            </Suspense>
        ) : page === "analytics" ? (
          <Suspense fallback={<p>Loading analytics…</p>}>
            <Analytics
              venue={venue}
              venueName={
                options.find((v) => String(v.id) === venue)?.name ??
                "All assigned venues"
              }
            />
          </Suspense>
        ) : page === "finance" ? (
          <Finance venue={venue} />
        ) : page === "check-in" ? (
          <Gate key={venue} venue={venue} />
        ) : (
          <Page key={page + venue} page={page} ctx={ctx} notify={M} />
        )}
      </main>
    </div>
  );
}
type Context = {
  venues: Row[];
  events: Row[];
  rooms: Row[];
  venue: string;
  root: boolean;
};
const today = (back = 0) =>
  local(new Date(Date.now() - 86400000 * back), "Asia/Kolkata").slice(0, 10);
function Page({
  page,
  ctx,
  notify,
}: {
  page: string;
  ctx: Context;
  notify: (s: string) => void;
}) {
  const client = useQueryClient();
  const [editing, E] = useState<Row | null>(null),
    [search, S] = useState(""),
    [status, T] = useState(""),
    [num, N] = useState(0),
    [busy, B] = useState(false),
    [error, Err] = useState("");
  const [from, F] = useState(page === "dashboard" ? today(6) : ""),
    [to, D] = useState(page === "dashboard" ? today() : ""),
    [event, H] = useState("");
  const reports = ["dashboard", "bookings", "payments", "refunds"].includes(
    page,
  );
  const related = useQuery<Row[]>({
    queryKey: ["admin", "related", ctx.venue],
    enabled: ["venues", "events"].includes(page),
    queryFn: async () =>
      (
        await api<Row>(
          "/admin/shows" + (ctx.venue ? "?venue_id=" + ctx.venue : ""),
        )
      ).items,
  });
  const params = new URLSearchParams();
  if (ctx.venue && page !== "administrators") params.set("venue_id", ctx.venue);
  if (from) params.set("from", from + "T00:00:00+05:30");
  if (to) params.set("to", to + "T23:59:59.999999+05:30");
  if (event) params.set("event_id", event);
  const q = useQuery<Row>({
    queryKey: ["admin", page, params.toString(), "page"],
    queryFn: () => api("/admin/" + page + "?" + params),
    refetchInterval: reports ? 30000 : false,
  });
  async function save(method: string, path: string, body?: Row) {
    if (busy) return;
    if (
      (method === "DELETE" ||
        path.endsWith("/cancel") ||
        page === "administrators") &&
      !confirm("Confirm this change to " + sections[page] + "?")
    )
      return;
    B(true);
    Err("");
    try {
      const r = await api<Row>("/admin/" + path, {
        method,
        body: body ? JSON.stringify(body) : undefined,
      });
      const id = r?.[page.slice(0, -1)]?.id || r?.id;
      await client.invalidateQueries({ queryKey: ["admin"] });
      E(null);
      notify(sections[page] + " updated" + (id ? " · ID " + id : ""));
    } catch (err) {
      Err((err as Error).message);
    } finally {
      B(false);
    }
  }
  const all: Row[] = q.data?.items || q.data?.upcoming || [];
  const rows = all.filter(
    (r) =>
      (!status || r.status === status) &&
      JSON.stringify(r).toLowerCase().includes(search.toLowerCase()),
  );
  const create = names[page] && (page !== "venues" || ctx.root);
  const name = (id: number) =>
    ctx.venues.find((v) => v.id === id)?.name || "Global";
  return (
    <>
      <div className="line">
        <h1>{sections[page]}</h1>
        {create && (
          <button
            onClick={() => {
              E({});
              Err("");
            }}
          >
            + {page === "administrators" ? "Assign" : "Add"} {names[page]}
          </button>
        )}
        <button className="light" onClick={() => client.invalidateQueries()}>
          <RefreshCw size={15} />
          Refresh
        </button>
      </div>
      {reports && (
        <div className="line filters">
          <div className="ranges">
            {[1, 7, 30].map((n) => (
              <button
                key={n}
                aria-pressed={from === today(n - 1) && to === today()}
                className="light"
                onClick={() => {
                  F(today(n - 1));
                  D(today());
                  N(0);
                }}
              >
                {n === 1 ? "Today" : n + " days"}
              </button>
            ))}
          </div>
          <label>
            From · IST
            <input
              type="date"
              value={from}
              onChange={(e) => {
                F(e.target.value);
                N(0);
              }}
            />
          </label>
          <label>
            Through · IST
            <input
              type="date"
              value={to}
              onChange={(e) => {
                D(e.target.value);
                N(0);
              }}
            />
          </label>
          <select
            aria-label="Filter event"
            value={event}
            onChange={(e) => {
              H(e.target.value);
              N(0);
            }}
          >
            <option value="">All events</option>
            {ctx.events.map((x) => (
              <option value={x.id} key={x.id}>
                {x.title}
              </option>
            ))}
          </select>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {editing && (
        <Editor
          key={editing.id || "new"}
          page={page}
          ctx={ctx}
          item={editing}
          save={save}
          busy={busy}
          close={() => {
            E(null);
            Err("");
          }}
        />
      )}
      {q.isError ? (
        <p role="alert">{q.error.message}</p>
      ) : q.isLoading ? (
        <p>Loading…</p>
      ) : (
        <>
          {page === "dashboard" && <Dashboard data={q.data!} />}
          <div className="line">
            <h2>
              {page === "dashboard"
                ? "Upcoming shows"
                : rows.length + " records"}
            </h2>
            <input
              placeholder="Search records"
              value={search}
              onChange={(e) => {
                S(e.target.value);
                N(0);
              }}
            />
            <select
              aria-label="Status"
              value={status}
              onChange={(e) => {
                T(e.target.value);
                N(0);
              }}
            >
              <option value="">All statuses</option>
              {[...new Set(all.map((r) => r.status).filter(Boolean))].map(
                (x) => (
                  <option key={x}>{x}</option>
                ),
              )}
            </select>
          </div>
          <div className="sheet">
            <table>
              <thead>
                <tr>
                  <th>Record</th>
                  <th>Details</th>
                  <th>Status / Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.slice(num * 10, num * 10 + 10).map((r) => {
                  const edit =
                    names[page] &&
                    (ctx.root || page !== "events" || r.venue_id);
                  return (
                    <tr key={r.id}>
                      <td>
                        <strong>
                          {r.title ||
                            r.name ||
                            r.event_title ||
                            r.email ||
                            r.reference ||
                            r.action}
                        </strong>
                        <br />
                        <small>#{r.id}</small>
                      </td>
                      <td>
                        {r.event_title ? (
                          <>
                            {r.venue.name} · {r.auditorium.name}
                            <br />
                            {new Date(r.starts_at).toLocaleString("en-IN", {
                              timeZone: ctx.venues.find(
                                (v) => v.id === r.venue_id,
                              )?.timezone,
                            })}{" "}
                            ·{" "}
                            {Object.keys(r.tiers ?? {}).length
                              ? Object.keys(r.tiers)
                                  .map(
                                    (t) =>
                                      tierName(t) +
                                      " " +
                                      money.format(
                                        Number(r.tier_prices?.[t] ?? r.price),
                                      ),
                                  )
                                  .join(" · ")
                              : money.format(+r.price)}
                          </>
                        ) : r.reference ? (
                          <>
                            {r.event} · {r.venue} · {r.seats}
                            <br />
                            {r.customer} · {money.format(+r.amount)} ·{" "}
                            {r.provider}
                            <br />
                            {r.payments}
                            <br />
                            Created {new Date(r.created).toLocaleString()} ·
                            Updated {new Date(r.updated).toLocaleString()}
                          </>
                        ) : r.action ? (
                          <details>
                            <summary>
                              Actor #{r.actor} · {name(r.venue_id)} ·{" "}
                              {new Date(r.created).toLocaleString()}
                            </summary>
                            Record #{r.entity} {JSON.stringify(r.changes)}
                          </details>
                        ) : r.venue_ids ? (
                          r.venue_ids.map(name).join(", ")
                        ) : r.title ? (
                          [
                            name(r.venue_id),
                            r.category,
                            r.language,
                            r.duration_minutes + " min",
                          ].join(" · ")
                        ) : r.city ? (
                          <>
                            {r.city} · {r.address}
                            <br />
                            {ctx.rooms
                              .filter((x) => x.venue_id === r.id)
                              .map((x) => x.name + " (" + x.seat_count + ")")
                              .join(", ")}
                          </>
                        ) : (
                          name(r.venue_id) + " · " + r.seat_count + " seats"
                        )}
                      </td>
                      <td>
                        {related.data &&
                          ["events", "venues"].includes(page) && (
                            <details>
                              <summary>Shows</summary>
                              {related.data
                                .filter(
                                  (x) =>
                                    (page === "venues"
                                      ? x.venue_id
                                      : x.event_id) === r.id,
                                )
                                .map((x) => (
                                  <p key={x.id}>
                                    {x.event_title} / {x.auditorium.name} /{" "}
                                    {new Date(x.starts_at).toLocaleString()} /{" "}
                                    {x.status}
                                  </p>
                                ))}
                            </details>
                          )}
                        {r.status && (
                          <span className="badge" data-status={r.status}>
                            {r.status}
                          </span>
                        )}
                        <div className="line">
                          {edit && (
                            <button
                              className="light"
                              onClick={() => {
                                E(r);
                                Err("");
                                window.scrollTo(0, 0);
                              }}
                            >
                              Edit
                            </button>
                          )}
                          {edit &&
                            ((page === "events" && r.status === "ACTIVE") ||
                              page === "administrators") && (
                              <button
                                disabled={busy}
                                onClick={() =>
                                  save("DELETE", page + "/" + r.id)
                                }
                              >
                                {page === "events" ? "Deactivate" : "Revoke"}
                              </button>
                            )}
                          {page === "shows" && r.status === "SCHEDULED" && (
                            <button
                              disabled={busy}
                              onClick={() =>
                                save("POST", "shows/" + r.id + "/cancel", {})
                              }
                            >
                              Cancel
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!rows.length && <p>No matching records.</p>}
          </div>
          <div className="line pager">
            <button disabled={!num} onClick={() => N(num - 1)}>
              Previous
            </button>
            Page {num + 1}
            <button
              disabled={(num + 1) * 10 >= rows.length}
              onClick={() => N(num + 1)}
            >
              Next
            </button>
          </div>
        </>
      )}
    </>
  );
}

function Dashboard({ data }: { data: Row }) {
  return (
    <>
      <div className="tiles">
        {Object.entries(data.metrics).map(([k, v]) => (
          <article key={k}>
            <small>
              <Icon name={k} />
              {
                {
                  gross: "Gross sales",
                  net: "Net sales",
                  refunded: "Refunded",
                  bookings: "Bookings",
                  tickets: "Tickets sold",
                  occupancy: "Occupancy",
                  pending: "Pending",
                  failed: "Failed",
                }[k]
              }
            </small>
            <h2>
              {["gross", "net", "refunded"].includes(k)
                ? money.format(Number(v))
                : String(v) + (k === "occupancy" ? "%" : "")}
            </h2>
          </article>
        ))}
      </div>
      <details className="notes">
        <summary>Includes simulated activity · How metrics work</summary>
        Occupancy uses show dates. Sales use payment dates. Upcoming shows
        include future dates outside the filter.
      </details>
      <div className="tiles charts">
        {["sales", "bookings"].map((k) => (
          <article key={k}>
            <h2>
              {k === "sales" ? "Gross sales · INR" : "Confirmed bookings"}
            </h2>
            {data.daily.length ? (
              <ResponsiveContainer width="100%" height={175}>
                <LineChart data={data.daily}>
                  <CartesianGrid
                    vertical={false}
                    stroke="#e9ebf4"
                    strokeDasharray="4 4"
                  />
                  <XAxis
                    dataKey="date"
                    axisLine={false}
                    tickLine={false}
                    tickMargin={10}
                    tickFormatter={(d) => String(d).slice(5)}
                  />
                  <YAxis
                    width={48}
                    axisLine={false}
                    tickLine={false}
                    allowDecimals={false}
                  />
                  <Tooltip />
                  <Line
                    dataKey={k}
                    stroke={k === "sales" ? "#6650e3" : "#09857f"}
                    strokeWidth={2.5}
                    dot={{ r: 3, fill: "white" }}
                  />
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <p>No activity in this period.</p>
            )}
          </article>
        ))}
        {["events", "venues"].map((k) => (
          <article key={k}>
            <h2>Top {k} · tickets</h2>
            {!data[k].length && (
              <p className="empty-state">No tickets sold in this period.</p>
            )}
            {data[k].map(([title, count]: [string, number]) => (
              <p key={title} className="rank">
                {title}
                <strong>{count}</strong>
                <progress value={count} max={data[k][0][1]} />
              </p>
            ))}
          </article>
        ))}
      </div>
    </>
  );
}

function Editor({
  page,
  item,
  ctx,
  save,
  busy,
  close,
}: {
  page: string;
  item: Row;
  ctx: Context;
  save: (method: string, path: string, body: Row) => Promise<void>;
  busy: boolean;
  close: () => void;
}) {
  const [v, set] = useState<Row>({
    venue_id: ctx.venue,
    venue_ids: [],
    timezone: "Asia/Kolkata",
    duration_minutes: 120,
    row_labels: "A,B,C,D",
    seats_per_row: 10,
    price: "250.00",
    tier_prices: {},
    changes: [],
    ...item,
  });
  const [error, err] = useState("");
  const zone =
    ctx.venues.find((x) => x.id == v.venue_id)?.timezone || "Asia/Kolkata";
  const locked = !!item.id;
  const dateFields = [
    "starts_at",
    "ends_at",
    "booking_opens_at",
    "booking_closes_at",
  ];
  const tiers: Record<string, number> =
    (locked
      ? item.tiers
      : ctx.rooms.find((x) => x.id == v.auditorium_id)?.tiers) ?? {};
  const duration =
    ctx.events.find((x) => x.id == v.event_id)?.duration_minutes || 120;
  function update(key: string, value: any) {
    const next = { ...v, [key]: value };
    if (key === "auditorium_id" || key === "venue_id") next.tier_prices = {};
    if (key === "venue_id" && page === "shows") {
      next.auditorium_id = "";
      next.event_id = "";
    }
    if (key === "starts_at" && value) {
      try {
        const t = instant(value, zone).getTime();
        next.ends_at = local(new Date(t + duration * 60000), zone);
        next.booking_opens_at = local(new Date(), zone);
        next.booking_closes_at = local(new Date(t - 900000), zone);
      } catch {
        err("Invalid local time");
      }
    }
    set(next);
  }
  function field(key: string, label: string, type = "text", disabled = false) {
    const value = v[key] ?? "";
    return (
      <label>
        {label}
        <input
          required={!["poster_url", "description"].includes(key)}
          type={type}
          disabled={disabled}
          value={
            type === "datetime-local" && value.endsWith("Z")
              ? local(new Date(value), zone)
              : type === "datetime-local" && value.length > 16
                ? local(new Date(value), zone)
                : value
          }
          onChange={(e) => update(key, e.target.value)}
        />
      </label>
    );
  }
  const [filters, setFilters] = useState<Record<string, string>>({});
  function picker(key: string, label: string, list: Row[], optional = false) {
    return (
      <label>
        {label}
        {!locked && list.length > 6 && (
          <input
            type="search"
            aria-label={"Find " + label}
            placeholder={"Find " + label}
            onChange={(e) =>
              setFilters({ ...filters, [key]: e.target.value.toLowerCase() })
            }
          />
        )}
        <select
          aria-label={label}
          required={!optional}
          disabled={locked}
          value={v[key] || ""}
          onChange={(e) => update(key, e.target.value)}
        >
          <option value="">{optional ? "Global" : "Choose " + label}</option>
          {list
            .filter(
              (x) =>
                x.id == v[key] ||
                [x.name, x.title, x.city]
                  .join(" ")
                  .toLowerCase()
                  .includes(filters[key] || ""),
            )
            .map((x) => (
              <option key={x.id} value={x.id}>
                {x.name || x.title}
                {x.city ? " · " + x.city : ""}
              </option>
            ))}
        </select>
      </label>
    );
  }
  const venue = picker(
    "venue_id",
    "Venue",
    ctx.venues,
    page === "events" && ctx.root,
  );
  const rows = String(v.row_labels)
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);
  async function submit(e: FormEvent) {
    e.preventDefault();
    err("");
    try {
      const body: Row = { ...v };
      if (page === "administrators") {
        if (!v.venue_ids.length) throw Error("Select venues or use Revoke.");
      }
      if (page === "events") {
        body.venue_id = Number(v.venue_id) || null;
        body.poster_url = v.poster_url || null;
      }
      if (page === "auditoriums") body.row_labels = rows;
      if (page === "shows") {
        for (const key of dateFields)
          body[key] =
            v[key].length > 16 ? v[key] : instant(v[key], zone).toISOString();
        body.price = String(v.price);
      }
      await save(
        locked ? "PATCH" : "POST",
        page + (locked ? "/" + v.id : ""),
        body,
      );
    } catch (e) {
      err((e as Error).message);
    }
  }
  return (
    <form onSubmit={submit}>
      <h2>
        {locked ? "Edit" : "New"} {names[page]}
      </h2>
      <div className="fields">
        {page === "events" && (
          <>
            {venue}
            {field("title", "Event title")}
            {field("category", "Category")}
            {field("language", "Language")}
            {field("duration_minutes", "Duration in minutes", "number")}
            {field("description", "Description")}
            {field("poster_url", "Poster URL", "url")}
            <article className="preview">
              <Poster
                key={v.poster_url}
                url={v.poster_url}
                category={v.category || "Event"}
              />
              <strong>{v.title || "Event preview"}</strong>
              <p>
                {[v.language, v.duration_minutes && v.duration_minutes + " min"]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              {v.description}
            </article>
          </>
        )}
        {page === "venues" && (
          <>
            {field("name", "Venue name")}
            {field("city", "City")}
            {field("address", "Address")}
            {field("timezone", "Time zone (IANA)")}
          </>
        )}
        {page === "administrators" && (
          <>
            {field("email", "Verified account email", "email", locked)}
            {ctx.venues.map((x) => (
              <label key={x.id}>
                <input
                  type="checkbox"
                  checked={v.venue_ids.includes(x.id)}
                  onChange={(e) =>
                    update(
                      "venue_ids",
                      e.target.checked
                        ? [...v.venue_ids, x.id]
                        : v.venue_ids.filter((id: number) => id !== x.id),
                    )
                  }
                />
                {x.name} · {x.city}
              </label>
            ))}
          </>
        )}
        {page === "auditoriums" && (
          <>
            {venue}
            {field("name", "Screen name")}
            {locked ? (
              <Seats
                id={v.id}
                changes={v.changes}
                onChange={(ch) => update("changes", ch)}
              />
            ) : (
              <>
                {field("row_labels", "Rows, separated by commas")}
                {field("seats_per_row", "Seats per row", "number")}
                <div className="layout">
                  <strong>
                    Preview · {rows.length * Number(v.seats_per_row)} seats
                  </strong>
                  {rows.slice(0, 26).map((row, i) => (
                    <div key={i}>
                      {Array.from(
                        { length: Math.min(100, Number(v.seats_per_row)) },
                        (_, j) => (
                          <span key={j}>
                            {row}
                            {j + 1}
                          </span>
                        ),
                      )}
                    </div>
                  ))}
                </div>
              </>
            )}
          </>
        )}
        {page === "shows" && (
          <>
            {venue}
            {picker(
              "auditorium_id",
              "Screen",
              ctx.rooms.filter((x) => x.venue_id == v.venue_id),
            )}
            {picker(
              "event_id",
              "Event",
              ctx.events.filter(
                (x) =>
                  x.status === "ACTIVE" &&
                  (!x.venue_id || x.venue_id == v.venue_id),
              ),
            )}
            {dateFields.map((k, i) => (
              <div key={k}>
                {field(
                  k,
                  ["Starts", "Ends", "Booking opens", "Booking closes"][i] +
                    " · " +
                    zone,
                  "datetime-local",
                )}
              </div>
            ))}
            {field("price", "Base price in INR")}
            {Object.entries(tiers)
              .filter(([t]) => t !== "STANDARD")
              .map(([tier, count]) => (
                <label key={tier}>
                  {tierName(tier)} · {count} seats (INR)
                  <input
                    type="number"
                    min="0.01"
                    max="99999999.99"
                    step="0.01"
                    placeholder={String(v.price)}
                    value={v.tier_prices[tier] ?? ""}
                    onChange={(e) => {
                      const prices = { ...v.tier_prices };
                      if (e.target.value) prices[tier] = e.target.value;
                      else delete prices[tier];
                      update("tier_prices", prices);
                    }}
                  />
                </label>
              ))}
            {Object.keys(tiers).length > 0 && (
              <div className="tier-summary">
                <p>
                  Blank tier prices use the base price. Changes to the screen
                  layout only apply when publishing a new show.
                </p>
                <div className="map-key">
                  {Object.entries(tiers).map(([t, n]) => (
                    <span key={t}>
                      <i data-tier={t} />
                      {n} {tierName(t)} ×{" "}
                      {money.format(Number(v.tier_prices[t] ?? v.price))}
                    </span>
                  ))}
                </div>
              </div>
            )}
            <p>
              {v.seat_count ??
                ctx.rooms.find((x) => x.id == v.auditorium_id)?.seat_count ??
                0}{" "}
              seats · {duration} min
            </p>
          </>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="line">
        <button disabled={busy}>
          {page === "shows" && !locked ? "Publish show" : "Save changes"}
        </button>
        <button type="button" className="light" onClick={close}>
          Close
        </button>
      </div>
    </form>
  );
}
function Seats({
  id,
  changes,
  onChange,
}: {
  id: number;
  changes: Change[];
  onChange: (ch: Change[]) => void;
}) {
  const q = useList("auditoriums/" + id + "/seats");
  if (q.isLoading) return <p>Loading layout…</p>;
  if (q.isError)
    return <p role="alert">Unable to load layout. Refresh to try again.</p>;
  return (
    <LayoutEditor
      seats={(q.data ?? []) as Chair[]}
      changes={changes}
      onChange={onChange}
    />
  );
}
