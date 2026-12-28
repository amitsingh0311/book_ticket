import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AreaChart,
  Area,
  BarChart,
  Bar,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Download,
  RefreshCw,
  ArrowDownRight,
  ArrowUpRight,
} from "lucide-react";
import { api } from "./api";
import {
  descriptions,
  downloadReport,
  type AnalyticsData,
  type Stats,
  type ShowResult,
  type ExportFormat,
} from "./report";
import "./analytics.css";

const money = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 2,
  minimumFractionDigits: 0,
});
const cash = (n: string | number) => money.format(Number(n));
const day = (ago: number) =>
  new Date(Date.now() + 19800000 - ago * 86400000).toISOString().slice(0, 10);
const modes: Record<string, string> = {
  LIVE: "Live",
  TEST: "Razorpay test",
  SIMULATED: "Simulated",
  LEGACY: "Legacy",
};
const pct = (n: number, d: number) => (d ? Math.round((n * 1000) / d) / 10 : 0);
const label = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "Asia/Kolkata",
  });
function Metrics({
  data,
  stats,
}: {
  data: AnalyticsData;
  stats: (keyof Stats)[];
}) {
  return (
    <div className="tiles">
      {stats.map((key) => {
        const value = Number(data.metrics[key]),
          before = Number(data.comparison[key]);
        const rate = key.endsWith("_rate"),
          currency = ["gross", "net", "refunded", "average"].includes(key);
        const fmt = (n: number) =>
          rate ? n + "%" : currency ? cash(n) : n.toLocaleString("en-IN");
        const delta = value - before;
        const change = rate
          ? Math.abs(delta).toFixed(1) + " pp"
          : before
            ? pct(Math.abs(delta), Math.abs(before)) + "%"
            : fmt(Math.abs(delta));
        return (
          <article key={key}>
            <small>{descriptions[key].replace(" (%)", "")}</small>
            <h2>{fmt(value)}</h2>
            <div className="delta" title={"Previous period · " + fmt(before)}>
              {delta ? (
                delta > 0 ? (
                  <ArrowUpRight size={15} />
                ) : (
                  <ArrowDownRight size={15} />
                )
              ) : null}
              {delta ? change + " · was " + fmt(before) : "No change"}
            </div>
          </article>
        );
      })}
    </div>
  );
}
function Segments({ data }: { data: AnalyticsData }) {
  const [key, setKey] = useState<"venues" | "events" | "tiers">("venues");
  const rows = data[key];
  return (
    <article>
      <div className="line">
        <h2>Revenue breakdown</h2>
        <div className="ranges">
          {(["venues", "events", "tiers"] as const).map((k) => (
            <button
              className="light"
              key={k}
              aria-pressed={k === key}
              onClick={() => setKey(k)}
            >
              {k === "tiers"
                ? "Seat tiers"
                : k === "venues"
                  ? "Venues"
                  : "Events"}
            </button>
          ))}
        </div>
      </div>
      {rows.length ? (
        <div className="report-scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>{key === "tiers" ? "Seats" : "Bookings"}</th>
                <th>Gross</th>
                <th>Refunded</th>
                <th>Net sales</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id ?? r.name}>
                  <td>{r.name}</td>
                  <td>{r.orders}</td>
                  <td>{cash(r.gross)}</td>
                  <td>{cash(r.refunded)}</td>
                  <td>
                    <strong>{cash(r.net)}</strong>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="empty-state">No paid bookings for this selection.</p>
      )}
    </article>
  );
}
function Revenue({ data }: { data: AnalyticsData }) {
  const hours = data.hours.map((orders, index) => ({
    hour: String(index).padStart(2, "0") + ":00",
    orders,
  }));
  const peak = Math.max(...data.hours);
  return (
    <>
      <Metrics data={data} stats={["net", "gross", "refunded", "orders"]} />
      <article>
        <h2>Sales over time</h2>
        <div className="chart-note">
          <span>Gross sales</span>
          <span>Net sales</span>
          <span>Refunds</span>
        </div>
        <ResponsiveContainer width="100%" height={260}>
          <AreaChart
            data={data.timeline.map((d) => ({
              ...d,
              gross: Number(d.gross),
              net: Number(d.net),
              refunded: Number(d.refunded),
            }))}
            margin={{ right: 16, top: 10 }}
          >
            <defs>
              <linearGradient id="trend" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#6151db" stopOpacity={0.22} />
                <stop offset="100%" stopColor="#6151db" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} strokeDasharray="3 4" />
            <XAxis
              dataKey="date"
              tickFormatter={(s) =>
                new Date(s + "T00:00:00Z").toLocaleDateString("en-IN", {
                  timeZone: "UTC",
                  month: "short",
                  ...(data.grain === "month"
                    ? { year: "2-digit" }
                    : { day: "numeric" }),
                })
              }
              minTickGap={22}
            />
            <YAxis
              width={60}
              tickFormatter={(n) =>
                new Intl.NumberFormat("en-IN", { notation: "compact" }).format(
                  n,
                )
              }
            />
            <Tooltip formatter={(v) => cash(Number(v))} />
            <Area
              isAnimationActive={false}
              dot={data.timeline.length <= 12 ? { r: 3 } : false}
              dataKey="gross"
              name="Gross sales"
              stroke="#09857f"
              strokeDasharray="5 3"
              fill="none"
              strokeWidth={2}
            />
            <Area
              isAnimationActive={false}
              dot={data.timeline.length <= 12 ? { r: 3 } : false}
              dataKey="net"
              name="Net sales"
              stroke="#6151db"
              fill="url(#trend)"
              strokeWidth={2.5}
            />
            <Area
              isAnimationActive={false}
              dot={data.timeline.length <= 12 ? { r: 3 } : false}
              dataKey="refunded"
              name="Refunds"
              stroke="#c15166"
              fill="none"
              strokeWidth={2}
            />
          </AreaChart>
        </ResponsiveContainer>
      </article>
      <Segments data={data} />
      <div className="line">
        <h2>Customers and bookings</h2>
      </div>
      <Metrics
        data={data}
        stats={[
          "average",
          "customers",
          "new",
          "returning",
          "repeat_rate",
          "cancelled",
          "cancellation_rate",
          "refund_rate",
        ]}
      />
      <article>
        <h2>Booking hours · IST</h2>
        <p className="muted">
          {peak
            ? "Peak hour · " +
              hours
                .filter((h) => h.orders === peak)
                .map((h) => h.hour)
                .join(", ") +
              " · " +
              peak +
              " bookings per peak hour"
            : "No bookings during this period."}
        </p>
        <ResponsiveContainer width="100%" height={210}>
          <BarChart data={hours}>
            <XAxis dataKey="hour" interval={3} />
            <YAxis width={36} allowDecimals={false} />
            <Tooltip />
            <Bar
              dataKey="orders"
              name="Bookings"
              fill="#6552d9"
              radius={[4, 4, 0, 0]}
            />
          </BarChart>
        </ResponsiveContainer>
      </article>
      <p className="notes">
        New customers made their first paid booking in this period. Returning
        customers bought earlier. Repeat rate also counts new customers who
        bought again. All three use the selected venue scope and payment mode.
        Refund and cancellation rates use paid bookings. Changes in rates are
        percentage points (pp).
      </p>
    </>
  );
}
function Cost({ show }: { show: ShowResult }) {
  const [edit, setEdit] = useState(false),
    [saving, setSaving] = useState(false),
    [error, setError] = useState("");
  const client = useQueryClient();
  if (!edit)
    return (
      <button className="light" onClick={() => setEdit(true)}>
        {show.cost === null ? "Add cost" : cash(show.cost) + " · Edit"}
      </button>
    );
  return (
    <form
      className="cost"
      onSubmit={async (e) => {
        e.preventDefault();
        const cost = new FormData(e.currentTarget).get("cost");
        setSaving(true);
        setError("");
        try {
          await api("/admin/analytics/shows/" + show.id + "/cost", {
            method: "PATCH",
            body: JSON.stringify({ cost: cost || null }),
          });
          await client.invalidateQueries({ queryKey: ["admin", "analytics"] });
          setEdit(false);
        } catch (e) {
          setError((e as Error).message);
        } finally {
          setSaving(false);
        }
      }}
    >
      <input
        type="number"
        aria-label="Show cost in INR"
        placeholder="INR"
        min="0"
        step=".01"
        max="999999999999.99"
        name="cost"
        defaultValue={show.cost ?? ""}
      />
      <button disabled={saving}>Save</button>
      <button type="button" className="light" onClick={() => setEdit(false)}>
        Cancel
      </button>
      <small>Clear to remove cost.</small>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
function Performance({ data }: { data: AnalyticsData }) {
  const [screen, setScreen] = useState(""),
    [sort, setSort] = useState("date");
  const room =
    data.screens.find((s) => s.id === Number(screen)) ??
    data.screens.find((s) => s.shows) ??
    data.screens[0];
  const cells = data.heat.filter((c) => c.screen_id === room?.id);
  const rows = new Map<string, typeof cells>();
  for (const c of cells) {
    if (!rows.has(c.row)) rows.set(c.row, []);
    rows.get(c.row)!.push(c);
  }
  const sold = data.shows.reduce((n, s) => n + s.sold, 0),
    capacity = data.shows.reduce((n, s) => n + s.capacity, 0);
  const ranked = data.shows
    .filter((s) => s.profit !== null)
    .sort((a, b) => Number(b.profit) - Number(a.profit));
  const list =
    sort === "date"
      ? data.shows
      : sort === "high"
        ? ranked
        : [...ranked].reverse();
  return (
    <>
      <div className="tiles">
        {[
          ["Occupancy", pct(sold, capacity) + "%"],
          ["Shows", data.shows.length],
          ["Sold seats", sold],
          ["Unsold seats", capacity - sold],
        ].map(([title, value]) => (
          <article key={title}>
            <small>{title}</small>
            <h2>{value}</h2>
          </article>
        ))}
      </div>
      <article>
        <div className="line">
          <h2>Seat occupancy</h2>
          <select
            aria-label="Heatmap screen"
            value={room?.id ?? ""}
            onChange={(e) => setScreen(e.target.value)}
          >
            {data.screens.map((r) => (
              <option key={r.id} value={r.id}>
                {r.venue} · {r.name}
              </option>
            ))}
          </select>
        </div>
        {cells.length ? (
          <>
            <p className="muted">
              Share of bookable shows sold at each seat. Darker seats sold more
              often.
            </p>
            <div className="heat" tabIndex={0}>
              {[...rows].map(([name, seats]) => (
                <div key={name}>
                  <b>{name}</b>
                  {seats.map((s) => {
                    const rate = pct(s.sold, s.capacity);
                    return (
                      <span
                        key={s.number}
                        style={{
                          gridColumn: s.number + 1,
                          backgroundColor:
                            "hsl(249 61% " + (96 - rate * 0.56) + "%)",
                          color: rate >= 55 ? "white" : "#201a49",
                        }}
                        title={
                          s.row +
                          s.number +
                          " · " +
                          s.sold +
                          " of " +
                          s.capacity +
                          " sold"
                        }
                      >
                        <small>
                          {s.row}
                          {s.number}
                        </small>
                        {rate}%
                      </span>
                    );
                  })}
                </div>
              ))}
            </div>
          </>
        ) : (
          <p className="empty-state">
            No bookable seats for this screen in the selected period.
          </p>
        )}
      </article>
      <article>
        <h2>Screen utilization</h2>
        <p className="muted">
          Scheduled hours within the period as a share of total calendar hours.
          Inventory includes all payment modes.
        </p>
        <div className="report-scroll">
          <table>
            <thead>
              <tr>
                <th>Screen</th>
                <th>Shows</th>
                <th>Hours</th>
                <th>Utilization</th>
                <th>Unsold</th>
              </tr>
            </thead>
            <tbody>
              {data.screens.map((s) => (
                <tr key={s.id}>
                  <td>
                    {s.venue} · {s.name}
                  </td>
                  <td>{s.shows}</td>
                  <td>{s.hours}</td>
                  <td>{s.utilization}%</td>
                  <td>{s.unsold}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>
      <article>
        <div className="line">
          <h2>Show performance</h2>
          <select
            aria-label="Show ranking"
            value={sort}
            onChange={(e) => setSort(e.target.value)}
          >
            <option value="date">All shows by date</option>
            <option value="high">Highest profit</option>
            <option value="low">Lowest profit</option>
          </select>
        </div>
        <p className="muted">
          Profit uses lifetime net sales in {modes[data.mode]} mode minus the
          reported show cost. Costs are shared across modes. Only shows with
          costs are ranked.
        </p>
        {list.length ? (
          <div className="report-scroll">
            <table>
              <thead>
                <tr>
                  <th>Show</th>
                  <th>Occupancy</th>
                  <th>Unsold</th>
                  <th>Net sales</th>
                  <th>Cost · INR</th>
                  <th>Profit</th>
                </tr>
              </thead>
              <tbody>
                {list.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <strong>{s.title}</strong>
                      <small>
                        {s.venue} · {s.screen}
                        <br />
                        {label(s.starts)}
                      </small>
                    </td>
                    <td>{s.occupancy}%</td>
                    <td>{s.unsold}</td>
                    <td>{cash(s.net)}</td>
                    <td>
                      <Cost show={s} />
                    </td>
                    <td>{s.profit === null ? "—" : cash(s.profit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="empty-state">
            {data.shows.length
              ? "Add costs under All shows by date to rank shows."
              : "No scheduled shows start during these dates."}
          </p>
        )}
      </article>
    </>
  );
}
export default function Analytics({
  venue,
  venueName,
}: {
  venue: string;
  venueName: string;
}) {
  const [from, F] = useState(day(29)),
    [to, T] = useState(day(0)),
    [mode, M] = useState("AUTO"),
    [grain, G] = useState("day"),
    [tab, setTab] = useState("Sales");
  const [format, setFormat] = useState<ExportFormat>("Excel"),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const query = useQuery({
    queryKey: ["admin", "analytics", venue, from, to, mode, grain],
    queryFn: () =>
      api<AnalyticsData>(
        "/admin/analytics?" +
          new URLSearchParams({ from, to, mode, grain, venue_id: venue }),
      ),
    enabled: !!from && !!to,
  });
  const data = query.data;
  return (
    <section className="insights">
      <div className="line">
        <h1>Analytics</h1>
        <button
          className="light"
          aria-label="Refresh analytics"
          disabled={!from || !to || query.isFetching}
          onClick={() => query.refetch()}
        >
          <RefreshCw size={15} />
        </button>
        <select
          aria-label="Export format"
          value={format}
          onChange={(e) => setFormat(e.target.value as ExportFormat)}
        >
          {["Excel", "CSV", "PDF"].map((f) => (
            <option key={f}>{f}</option>
          ))}
        </select>
        <button
          disabled={busy || !data || query.isFetching || query.isError}
          onClick={async () => {
            if (!data) return;
            setBusy(true);
            setError("");
            try {
              await downloadReport(data, from, to, venueName, format);
            } catch {
              setError(
                "Unable to create report. Try again or select another format.",
              );
            } finally {
              setBusy(false);
            }
          }}
        >
          <Download size={16} />
          {busy ? "Preparing…" : "Export report"}
        </button>
      </div>
      <div className="line filters">
        <label>
          From · IST
          <input type="date" value={from} onChange={(e) => F(e.target.value)} />
        </label>
        <label>
          Through · IST
          <input type="date" value={to} onChange={(e) => T(e.target.value)} />
        </label>
        <label>
          Payment mode
          <select value={mode} onChange={(e) => M(e.target.value)}>
            <option value="AUTO">Auto · available sales</option>
            {Object.entries(modes).map(([key, v]) => (
              <option key={key} value={key}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Group sales
          <select value={grain} onChange={(e) => G(e.target.value)}>
            <option value="day">Daily</option>
            <option value="week">Weekly</option>
            <option value="month">Monthly</option>
          </select>
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      {query.isError ? (
        <p role="alert">{query.error.message}</p>
      ) : !data ? (
        <p className="empty-state">
          {from && to ? "Loading report…" : "Choose both dates."}
        </p>
      ) : (
        <>
          <div className="line tabs">
            {["Sales", "Theatres"].map((t) => (
              <button
                className="light"
                aria-pressed={tab === t}
                key={t}
                onClick={() => setTab(t)}
              >
                {t}
              </button>
            ))}
            <strong>{modes[data.mode]} · INR</strong>
          </div>
          {tab === "Sales" ? (
            <>
              <p className="notes">
                Compared with {data.previous_start} – {data.previous_end}. Sales
                use payment creation dates. Completed refunds reduce the
                original period.
              </p>
              <Revenue data={data} />
            </>
          ) : (
            <>
              <p className="notes">
                Shows by start date · All payment modes for seat counts ·
                Blocked seats excluded
              </p>
              <Performance data={data} />
            </>
          )}
        </>
      )}
    </section>
  );
}
