export type Balance = {
  gross: string;
  refunded: string;
  net: string;
  orders: number;
};
export type Stats = Balance & {
  customers: number;
  new: number;
  returning: number;
  repeat_rate: number;
  cancelled: number;
  cancellation_rate: number;
  refund_rate: number;
  average: string;
};
export type Segment = Balance & { name: string; id?: number };
type Screen = {
  id: number;
  venue: string;
  name: string;
  hours: number;
  utilization: number;
  shows: number;
  capacity: number;
  sold: number;
  unsold: number;
};
export type ShowResult = {
  id: number;
  title: string;
  starts: string;
  venue: string;
  screen: string;
  screen_id: number;
  capacity: number;
  sold: number;
  unsold: number;
  occupancy: number;
  net: string;
  cost: string | null;
  profit: string | null;
};
export type AnalyticsData = {
  mode: string;
  modes: string[];
  previous_start: string;
  previous_end: string;
  grain: string;
  metrics: Stats;
  comparison: Stats;
  hours: number[];
  timeline: (Balance & { date: string })[];
  venues: Segment[];
  events: Segment[];
  tiers: Segment[];
  shows: ShowResult[];
  screens: Screen[];
  heat: {
    screen_id: number;
    row: string;
    number: number;
    sold: number;
    capacity: number;
  }[];
};
export const descriptions: Record<keyof Stats, string> = {
  gross: "Gross sales",
  refunded: "Refunds",
  net: "Net sales",
  orders: "Paid bookings",
  average: "Average booking",
  customers: "Customers",
  new: "New customers",
  returning: "Returning customers",
  repeat_rate: "Repeat customers (%)",
  cancelled: "Cancelled bookings",
  cancellation_rate: "Cancellation rate (%)",
  refund_rate: "Refund rate (%)",
};
export type ExportFormat = "CSV" | "Excel" | "PDF";
type Value = string | number;
type Sheet = { name: string; rows: Value[][] };
const numeric = (value: string | null) => (value === null ? "" : Number(value));
export function tables(
  data: AnalyticsData,
  period: string,
  venue: string,
): Sheet[] {
  const balance = (r: Balance) => [r.orders, +r.gross, +r.refunded, +r.net];
  const segment = (name: string, rows: Segment[]) => ({
    name,
    rows: [
      [
        name,
        "ID",
        name === "Tiers" ? "Seats" : "Bookings",
        "Gross",
        "Refunded",
        "Net",
      ],
      ...rows.map((r) => [r.name, r.id ?? "", ...balance(r)]),
    ],
  });
  return [
    {
      name: "Overview",
      rows: [
        ["Tonight", "Selected", "Previous"],
        ["Venue", venue, ""],
        ["Payment mode", data.mode, ""],
        [
          "Period (IST)",
          period,
          data.previous_start + " – " + data.previous_end,
        ],
        ["Currency", "INR", "INR"],
        ...(Object.keys(descriptions) as (keyof Stats)[]).map((k) => [
          descriptions[k],
          Number(data.metrics[k]),
          Number(data.comparison[k]),
        ]),
      ],
    },
    {
      name: "Sales",
      rows: [
        ["Start of " + data.grain, "Bookings", "Gross", "Refunded", "Net"],
        ...data.timeline.map((d) => [d.date, ...balance(d)]),
      ],
    },
    segment("Venues", data.venues),
    segment("Events", data.events),
    segment("Tiers", data.tiers),
    {
      name: "Booking hours",
      rows: [
        ["Hour (IST)", "Paid bookings"],
        ...data.hours.map((n, h) => [h, n]),
      ],
    },
    {
      name: "Shows",
      rows: [
        [
          "Show",
          "ID",
          "Venue",
          "Screen",
          "Start (IST)",
          "Sold",
          "Unsold",
          "Filled %",
          "Net",
          "Cost",
          "Profit",
        ],
        ...data.shows.map((s) => [
          s.title,
          s.id,
          s.venue,
          s.screen,
          s.starts.slice(0, 16).replace("T", " "),
          s.sold,
          s.unsold,
          s.occupancy,
          +s.net,
          numeric(s.cost),
          numeric(s.profit),
        ]),
      ],
    },
    {
      name: "Screens",
      rows: [
        [
          "Venue",
          "Screen",
          "ID",
          "Shows",
          "Scheduled hours",
          "Use %",
          "Sold",
          "Unsold",
        ],
        ...data.screens.map((s) => [
          s.venue,
          s.name,
          s.id,
          s.shows,
          s.hours,
          s.utilization,
          s.sold,
          s.unsold,
        ]),
      ],
    },
    {
      name: "Seat occupancy",
      rows: [
        ["Screen ID", "Row", "Seat", "Sold", "Capacity", "Filled %"],
        ...data.heat.map((c) => [
          c.screen_id,
          c.row,
          c.number,
          c.sold,
          c.capacity,
          Math.round((c.sold * 1000) / c.capacity) / 10,
        ]),
      ],
    },
    {
      name: "Notes",
      rows: [
        ["Metric", "Definition"],
        [
          "Sales",
          "Confirmed purchases grouped by payment date. Completed refunds reduce the original period.",
        ],
        [
          "Show revenue",
          "Selected payment mode over each show's lifetime. Profit subtracts reported costs. Blank costs are unknown.",
        ],
        [
          "Seat counts",
          "All modes by show start time. Blocked seats excluded.",
        ],
        [
          "Use",
          "Scheduled hours within the period divided by 24 hours per day.",
        ],
        [
          "Returning",
          "A purchase before the period in the selected venue scope and payment mode.",
        ],
        [
          "Repeat",
          "Returning customers or buyers with multiple purchases during the period.",
        ],
      ],
    },
  ];
}
export function csvCell(value: Value) {
  let s = String(value);
  if (typeof value === "string" && /^[\s\uFEFF]*[=+@-]/.test(s)) s = "'" + s;
  return '"' + s.replaceAll('"', '""') + '"';
}
function save(blob: Blob, filename: string) {
  const link = document.createElement("a");
  link.download = filename;
  link.href = URL.createObjectURL(blob);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
export async function downloadReport(
  data: AnalyticsData,
  from: string,
  to: string,
  venue: string,
  format: ExportFormat,
) {
  const sheets = tables(data, from + " – " + to, venue);
  const filename = "tonight-" + data.mode + "-" + from + "-" + to;
  if (format === "CSV") {
    const rows = sheets.flatMap((s) => s.rows.map((row) => [s.name, ...row]));
    const width = Math.max(...sheets.map((s) => s.rows[0].length)) + 1;
    const body = rows
      .map((row) =>
        Array.from({ length: width }, (_, i) => csvCell(row[i] ?? "")).join(
          ",",
        ),
      )
      .join("\r\n");
    save(
      new Blob(["\ufeff" + body], { type: "text/csv;charset=utf-8" }),
      filename + ".csv",
    );
  } else if (format === "Excel") {
    const { default: excel } = await import("write-excel-file/browser");
    await excel(
      sheets.map((s) => ({
        sheet: s.name,
        columns: s.rows[0].map((_, i) => ({
          width: s.name === "Notes" && i === 1 ? 110 : i === 0 ? 32 : 24,
        })),
        data: s.rows.map((row, i) =>
          i
            ? row
            : row.map((value) => ({
                value: String(value),
                fontWeight: "bold" as const,
                backgroundColor: "#352F70",
                color: "#FFFFFF",
              })),
        ),
      })),
    ).toFile(filename + ".xlsx");
  } else {
    const { jsPDF } = await import("jspdf");
    const pdf = new jsPDF({
      orientation: "landscape",
      unit: "pt",
      format: "a4",
      compress: true,
    });
    const page = document.createElement("canvas");
    page.width = 1684;
    page.height = 1190;
    const ctx = page.getContext("2d")!;
    ctx.scale(2, 2);
    let n = 0,
      y = 0;
    function line(
      s: string,
      x: number,
      y: number,
      max: number,
      size = 10,
      color = "#262440",
      bold = false,
    ) {
      ctx.fillStyle = color;
      ctx.font =
        (bold ? "600 " : "400 ") + size + 'px "Inter Variable", sans-serif';
      ctx.fillText(s, x, y, max);
    }
    function flush() {
      if (n > 1) pdf.addPage();
      pdf.addImage(page.toDataURL("image/jpeg", 0.93), "JPEG", 0, 0, 842, 595);
    }
    function start() {
      if (n) flush();
      n++;
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, 842, 595);
      line(
        "Tonight   /   Business analytics",
        30,
        32,
        410,
        17,
        "#4538a9",
        true,
      );
      line(
        data.mode + "   ·   " + from + " – " + to + "   ·   IST / INR",
        520,
        32,
        290,
        11,
      );
      line(venue, 30, 51, 740);
      line("Page " + n, 764, 575, 58, 9);
      y = 75;
    }
    start();
    for (const { name, rows } of sheets) {
      const widths = rows[0].map((_, i) =>
        Math.min(
          70,
          Math.max(7, ...rows.slice(0, 150).map((r) => String(r[i]).length)),
        ),
      );
      const sum = widths.reduce((a, b) => a + b, 0);
      const draw = (row: Value[], idx: number) => {
        ctx.fillStyle = !idx ? "#eae8ff" : idx % 2 ? "#f6f7fa" : "white";
        ctx.fillRect(30, y, 782, 19);
        let x = 30;
        row.forEach((value, i) => {
          const width = (782 * widths[i]) / sum;
          line(String(value), x + 5, y + 13, width - 10, 9, "#242043", !idx);
          x += width;
        });
        y += 19;
      };
      function heading() {
        line(name, 30, y + 10, 760, 12, "#5041bd", true);
        y += 18;
        draw(rows[0], 0);
      }
      if (y > 490) start();
      heading();
      for (let i = 1; i < rows.length; i++) {
        if (y > 530) {
          start();
          heading();
        }
        draw(rows[i], i);
      }
      y += 16;
    }
    flush();
    pdf.save(filename + ".pdf");
  }
}
