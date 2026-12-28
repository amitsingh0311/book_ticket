import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw, TriangleAlert } from "lucide-react";
import { api } from "./api";

const labels = {
  gross: "Captured",
  refunded: "Refunded",
  net: "Net captured",
  pending: "Awaiting payment",
  outstanding: "Refunds outstanding",
};
type Alert = {
  payment_id: string;
  mode: string;
  reference: string;
  amount: string;
  status: string;
  issue: string;
  checked?: string;
};
type Report = {
  groups: Record<
    string,
    Record<keyof typeof labels, string> & { failed: number; count: number }
  >;
  alerts: Alert[];
  as_of: string;
};
const money = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
});
export default function Finance({ venue }: { venue: string }) {
  const [days, change] = useState(0);
  const query = useQuery({
    queryKey: ["admin", "finance", venue, days],
    refetchInterval: 30000,
    queryFn: () => {
      const filters = new URLSearchParams();
      if (venue) filters.set("venue_id", venue);
      if (days)
        filters.set(
          "from",
          new Date(Date.now() - days * 86400000).toISOString(),
        );
      return api<Report>("/admin/finance?" + filters);
    },
  });
  const data = query.data;
  return (
    <section className="finance">
      <div className="line">
        <h1>Finance</h1>
        <select
          aria-label="Payment period"
          value={days}
          onChange={(e) => change(+e.target.value)}
        >
          <option value={0}>All time</option>
          <option value={1}>Last 24 hours</option>
          <option value={7}>Last 7 days</option>
          <option value={30}>Last 30 days</option>
        </select>
        <button
          onClick={() => query.refetch()}
          disabled={query.isFetching}
          className="light"
        >
          <RefreshCw size={15} />
          Refresh
        </button>
      </div>
      <p className="muted">
        Grouped by payment creation date. Net captured deducts processed refunds
        and excludes gateway fees. Updates every 30 seconds.
      </p>
      {query.isError && <p role="alert">Unable to refresh finance data.</p>}
      {data ? (
        <>
          <div className="line">
            <TriangleAlert size={18} />
            <h2>Needs attention · {data.alerts.length}</h2>
            <small>Updated {new Date(data.as_of).toLocaleTimeString()}</small>
          </div>
          <div className="sheet">
            {data.alerts.length ? (
              <table>
                <thead>
                  <tr>
                    <th>Booking</th>
                    <th>Amount</th>
                    <th>Discrepancy</th>
                    <th>Capture checked</th>
                  </tr>
                </thead>
                <tbody>
                  {data.alerts.map((a) => (
                    <tr key={a.payment_id}>
                      <td>
                        <strong>{a.reference}</strong>
                        <small>
                          {a.mode} · {a.payment_id}
                        </small>
                      </td>
                      <td>{money.format(+a.amount)}</td>
                      <td>
                        <strong>{a.issue.replaceAll("_", " ")}</strong>
                        <small>{a.status}</small>
                      </td>
                      <td>
                        {a.checked
                          ? new Date(a.checked).toLocaleString()
                          : "No lookup recorded"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p>No flagged payments in this period.</p>
            )}
          </div>
          {!Object.keys(data.groups).length && (
            <p className="empty-state">No payments for this selection.</p>
          )}
          {Object.entries(data.groups).map(([mode, row]) => (
            <section key={mode}>
              <div className="line">
                <h2>
                  {
                    (
                      {
                        TEST: "Razorpay · Test",
                        SIMULATED: "Simulated payments",
                        LIVE: "Razorpay · Live",
                        LEGACY: "Razorpay · Unknown mode",
                      } as Record<string, string>
                    )[mode]
                  }
                </h2>
                <span>
                  {row.count} payments · {row.failed} failed
                </span>
              </div>
              <div className="tiles">
                {(Object.keys(labels) as (keyof typeof labels)[]).map((k) => (
                  <article key={k}>
                    <small>{labels[k]}</small>
                    <h2>{money.format(+row[k])}</h2>
                  </article>
                ))}
              </div>
            </section>
          ))}
        </>
      ) : (
        query.isLoading && <p className="empty-state">Loading payments…</p>
      )}
    </section>
  );
}
