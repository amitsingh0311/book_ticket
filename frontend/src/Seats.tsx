import { useState, useEffect, useRef } from "react";
import { Accessibility, Check, Minus, Plus, X } from "lucide-react";
import "./seats.css";

type Layout = {
  row_label: string;
  seat_number: number;
  category: string;
  accessible: boolean;
  aisle_after: boolean;
};
export type Place = Layout & {
  show_seat_id: number;
  price: string;
  status: "AVAILABLE" | "BOOKED" | "HELD" | "BLOCKED";
};
export type Chair = Layout & { id: number; active: boolean; label: string };
export type Change = {
  seat_id: number;
  original: Chair;
  category: string;
  active: boolean;
  accessible: boolean;
  aisle_after: boolean;
};

const levels = ["STANDARD", "SILVER", "GOLD", "PLATINUM", "RECLINER"];
const tools = [...levels, "ACCESSIBLE", "BLOCK", "AISLE"];
export const tierName = (t: string) => t[0] + t.slice(1).toLowerCase();
const text = (s: Layout) =>
  s.row_label +
  s.seat_number +
  " · " +
  tierName(s.category) +
  (s.accessible ? " · Accessible" : "");
const amount = (paise: number) =>
  "₹" +
  (paise / 100).toLocaleString("en-IN", {
    minimumFractionDigits: paise % 100 ? 2 : 0,
  });
export const totalPaise = (items: Place[]) =>
  items.reduce((n, s) => n + Math.round(+s.price * 100), 0);
function group<T extends Layout>(items: T[]) {
  const map = new Map<string, T[]>();
  for (const seat of items) {
    if (!map.has(seat.row_label)) map.set(seat.row_label, []);
    map.get(seat.row_label)!.push(seat);
  }
  return [...map].map(([row, seats]) => ({
    row,
    seats: seats.sort((a, b) => a.seat_number - b.seat_number),
  }));
}
function prices(items: Place[]) {
  const groups = new Map<string, Place[]>();
  for (const seat of items) {
    if (seat.status === "BLOCKED") continue;
    const key = seat.category + "-" + seat.price;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(seat);
  }
  return [...groups]
    .map(([key, seats]) => ({
      key,
      seats,
      tier: seats[0].category,
      unit: Math.round(+seats[0].price * 100),
    }))
    .sort((a, b) => a.unit - b.unit);
}
export function Breakdown({ items }: { items: Place[] }) {
  return (
    <div className="breakdown">
      {prices(items).map(({ key, seats, tier, unit }) => (
        <div key={key}>
          <span>
            <i data-tier={tier} />
            {tierName(tier)}{" "}
            <small>
              {seats.length} × {amount(unit)}
            </small>
          </span>
          <b>{amount(totalPaise(seats))}</b>
        </div>
      ))}
    </div>
  );
}
export function SeatMap({
  seats,
  selected,
  toggle,
}: {
  seats: Place[];
  selected: number[];
  toggle: (id: number) => void;
}) {
  const [zoom, setZoom] = useState(1);
  const scrollArea = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const el = scrollArea.current;
    if (!el) return;
    const observer = new ResizeObserver(() =>
      setWide(el.scrollWidth > el.clientWidth + 1),
    );
    observer.observe(el);
    if (el.firstElementChild) observer.observe(el.firstElementChild);
    return () => observer.disconnect();
  }, [seats]);
  const [access, setAccess] = useState(false);
  const accessible = seats.some((s) => s.accessible && s.status !== "BLOCKED");
  return (
    <>
      <div className="map-key">
        {prices(seats).map(({ key, tier, unit }) => (
          <span key={key}>
            <i data-tier={tier} />
            {tierName(tier)} <b>{amount(unit)}</b>
          </span>
        ))}
      </div>
      <div className="map-tools">
        {accessible && (
          <button aria-pressed={access} onClick={() => setAccess(!access)}>
            <Accessibility size={17} />
            Highlight accessible seats
          </button>
        )}
        <button
          aria-label="Zoom out"
          disabled={zoom === 0}
          onClick={() => setZoom(zoom - 1)}
        >
          <Minus size={16} />
        </button>
        <button
          aria-label="Zoom in"
          disabled={zoom === 2}
          onClick={() => setZoom(zoom + 1)}
        >
          <Plus size={16} />
        </button>
      </div>
      <div className="stage">SCREEN</div>
      {wide && <p className="map-hint">Scroll sideways to see more seats ↔</p>}
      <div
        ref={scrollArea}
        className="seat-map"
        data-zoom={zoom}
        tabIndex={0}
        aria-label="Seat rows"
      >
        <div className="map-inner">
          {group(seats).map(({ row, seats: chairs }) => (
            <div key={row} className="seat-grid">
              <b>{row}</b>
              {chairs.map((s) => {
                const picked = selected.includes(s.show_seat_id);
                const label =
                  text(s) +
                  " · " +
                  (s.status === "BLOCKED"
                    ? "Blocked"
                    : amount(totalPaise([s])) + " · " + s.status);
                return (
                  <button
                    key={s.show_seat_id}
                    aria-label={label}
                    title={label}
                    aria-pressed={picked}
                    data-tier={s.category}
                    data-gap={s.aisle_after}
                    data-dim={access && !s.accessible}
                    className={
                      "seat " +
                      s.status.toLowerCase() +
                      (picked ? " selected" : "")
                    }
                    disabled={
                      s.status !== "AVAILABLE" ||
                      (!picked && selected.length >= 10)
                    }
                    onClick={() => toggle(s.show_seat_id)}
                  >
                    {s.status === "BLOCKED" ? (
                      <X size={14} />
                    ) : picked ? (
                      <Check size={15} />
                    ) : s.accessible ? (
                      <Accessibility size={16} />
                    ) : null}
                    {s.status !== "BLOCKED" && s.seat_number}
                  </button>
                );
              })}
              <b>{row}</b>
            </div>
          ))}
        </div>
      </div>
      <div className="seat-states">
        <span>Available</span>
        <span>Selected</span>
        <span>Held</span>
        <span>Booked</span>
        {seats.some((s) => s.status === "BLOCKED") && <span>Blocked</span>}
      </div>
    </>
  );
}

export function LayoutEditor({
  seats,
  changes,
  onChange,
}: {
  seats: Chair[];
  changes: Change[];
  onChange: (changes: Change[]) => void;
}) {
  const [tool, setTool] = useState("GOLD");
  const map = new Map(changes.map((c) => [c.seat_id, c]));
  const current = seats.map((s) => ({ ...s, ...map.get(s.id) }));
  const rows = group(current);
  function paint(batch: Chair[]) {
    const flag =
      tool === "ACCESSIBLE"
        ? "accessible"
        : tool === "BLOCK"
          ? "active"
          : tool === "AISLE"
            ? "aisle_after"
            : null;
    const enable =
      flag === "active"
        ? batch.every((s) => !s.active)
        : flag
          ? !batch.every((s) => s[flag])
          : false;
    for (const s of batch) {
      const orig = map.get(s.id)?.original ?? seats.find((x) => x.id === s.id)!;
      const change: Change = {
        seat_id: s.id,
        original: orig,
        active: s.active,
        accessible: s.accessible,
        aisle_after: s.aisle_after,
        category: s.category,
      };
      if (flag) change[flag] = enable;
      else change.category = tool;
      if (
        change.active === orig.active &&
        change.accessible === orig.accessible &&
        change.aisle_after === orig.aisle_after &&
        change.category === orig.category
      )
        map.delete(s.id);
      else map.set(s.id, change);
    }
    onChange([...map.values()]);
  }
  return (
    <div className="plan">
      <h3>Seat layout</h3>
      <p>
        Changes apply to newly published shows. Select a tool, then a seat or
        row. Save changes when done.
      </p>
      <div className="brushes">
        {tools.map((t) => (
          <button
            key={t}
            type="button"
            aria-pressed={t === tool}
            onClick={() => setTool(t)}
          >
            <i data-tier={t} />
            {t === "AISLE"
              ? "Aisle after"
              : t === "BLOCK"
                ? "Block / unblock"
                : tierName(t)}
          </button>
        ))}
      </div>
      <p>
        {tool === "AISLE"
          ? "Select a seat to add spacing after it, or a column number for a full aisle."
          : "Row labels apply the selected tool to the entire row."}
      </p>
      <div className="stage">SCREEN</div>
      <div className="seat-map">
        <div className="map-inner">
          {tool === "AISLE" && (
            <div className="seat-grid">
              <b />
              {Array.from(
                { length: Math.max(...rows.map((r) => r.seats.length)) },
                (_, i) => (
                  <button
                    type="button"
                    key={i}
                    className="seat"
                    data-gap={rows[0].seats[i]?.aisle_after}
                    onClick={() =>
                      paint(current.filter((s) => s.seat_number === i + 1))
                    }
                    aria-label={"Aisle after column " + (i + 1)}
                  >
                    {i + 1}
                  </button>
                ),
              )}
            </div>
          )}
          {rows.map(({ row, seats: chairs }) => (
            <div key={row} className="seat-grid">
              <button
                type="button"
                className="row-tool"
                aria-label={"Apply to row " + row}
                onClick={() => paint(chairs)}
              >
                {row}
              </button>
              {chairs.map((s) => (
                <button
                  type="button"
                  key={s.id}
                  data-tier={s.category}
                  data-gap={s.aisle_after}
                  className={"seat " + (s.active ? "available" : "blocked")}
                  onClick={() => paint([s])}
                  aria-label={text(s) + (s.active ? "" : " · Blocked")}
                  title={text(s)}
                >
                  {!s.active ? (
                    <X size={13} />
                  ) : s.accessible ? (
                    <Accessibility size={15} />
                  ) : null}
                  {s.seat_number}
                </button>
              ))}
            </div>
          ))}
        </div>
      </div>
      <div className="line">
        <strong>
          {current.filter((s) => s.active).length} bookable ·{" "}
          {current.filter((s) => !s.active).length} blocked · {changes.length}{" "}
          changed
        </strong>
        <button
          type="button"
          className="light"
          disabled={!changes.length}
          onClick={() => onChange([])}
        >
          Reset changes
        </button>
      </div>
    </div>
  );
}
