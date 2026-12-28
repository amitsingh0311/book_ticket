import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ScanLine, Camera } from "lucide-react";
import { api } from "./api";

type Session = {
  id: number;
  event_title: string;
  venue: { name: string };
  auditorium: { name: string };
  starts_at: string;
  ends_at: string;
  status: string;
};
type Counts = {
  total: number;
  admitted: number;
  opens_at: string;
  closes_at: string;
  recent: { seat: string; at: string }[];
};
const time = (value: string) =>
  new Date(value).toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short",
  });

function Reader({ show }: { show: Session }) {
  const endpoint = "/admin/check-in/" + show.id;
  const stats = useQuery({
    queryKey: ["admin", "gate", show.id],
    queryFn: () => api<Counts>(endpoint),
    refetchInterval: 5000,
  });
  const [camera, setCamera] = useState(false);
  const [code, setCode] = useState("");
  const [result, setResult] = useState<{ ok: boolean; text: string }>();
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const video = useRef<HTMLVideoElement>(null);
  async function admit(value: string) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setResult(undefined);
    setCamera(false);
    try {
      const receipt = await api<{ seat: string }>(endpoint, {
        method: "POST",
        body: JSON.stringify({ code: value }),
      });
      setResult({ ok: true, text: "Admitted · Seat " + receipt.seat });
      setCode("");
      await stats.refetch();
    } catch (e) {
      setResult({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
      lock.current = false;
    }
  }
  useEffect(() => {
    if (!camera) return;
    let stopped = false,
      timer = 0,
      stream: MediaStream | undefined;
    const stop = () => {
      stopped = true;
      clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
    };
    async function start() {
      const { default: read } = await import("jsqr");
      if (stopped) return;
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      const el = video.current;
      if (stopped || !el) {
        stop();
        return;
      }
      el.srcObject = stream;
      await el.play();
      const canvas = document.createElement("canvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
      function scan() {
        if (stopped || !el) return;
        if (el.readyState >= 2 && el.videoWidth) {
          const w = (canvas.width = Math.min(720, el.videoWidth));
          const h = (canvas.height = Math.round(
            (w * el.videoHeight) / el.videoWidth,
          ));
          ctx.drawImage(el, 0, 0, w, h);
          const decoded = read(ctx.getImageData(0, 0, w, h).data, w, h, {
            inversionAttempts: "dontInvert",
          });
          if (decoded) {
            stop();
            void admit(decoded.data);
            return;
          }
        }
        timer = window.setTimeout(scan, 180);
      }
      scan();
    }
    void start().catch(() => {
      if (!stopped) {
        stop();
        setCamera(false);
        setResult({
          ok: false,
          text: "Camera unavailable. Allow camera access over HTTPS or localhost, or enter the ticket code.",
        });
      }
    });
    return stop;
  }, [camera]);
  const data = stats.data;
  const open =
    data &&
    Date.parse(data.opens_at) <= Date.now() &&
    Date.now() < Date.parse(data.closes_at);
  return (
    <div className="tiles charts gate">
      <article>
        <h2>Admit a guest</h2>
        {data && (
          <p className="muted">
            Entry {open ? "open" : "closed"} · {time(data.opens_at)} –{" "}
            {time(data.closes_at)}
          </p>
        )}
        {result && <p role={result.ok ? "status" : "alert"}>{result.text}</p>}
        {camera && (
          <video ref={video} muted playsInline aria-label="Ticket scanner" />
        )}
        <button
          disabled={busy || (!open && !camera)}
          onClick={() => {
            setResult(undefined);
            setCamera(!camera);
          }}
        >
          <Camera size={17} />
          {camera ? "Stop camera" : "Scan and admit"}
        </button>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void admit(code);
          }}
        >
          <label>
            Ticket code
            <input
              required
              autoComplete="off"
              value={code}
              maxLength={64}
              onChange={(e) => {
                setResult(undefined);
                setCode(e.target.value);
              }}
              placeholder="Enter the code below the QR"
            />
          </label>
          <button disabled={!open || busy || !code.trim() || camera}>
            {busy ? "Checking…" : "Verify and admit"}
          </button>
        </form>
      </article>
      <article>
        <h2>Live attendance</h2>
        {stats.isError ? (
          <p role="alert">Could not refresh attendance.</p>
        ) : data ? (
          <>
            <strong>
              {data.admitted} / {data.total}
            </strong>
            <progress value={data.admitted} max={data.total || 1} />
            <p className="muted">
              {data.total - data.admitted} remaining · Updated every 5 seconds
            </p>
            <h3>Recent entries</h3>
            {!data.recent.length && <p>No entries yet.</p>}
            {data.recent.map((row) => (
              <div key={row.seat} className="price-row">
                <b>Seat {row.seat}</b>
                {time(row.at)}
              </div>
            ))}
          </>
        ) : (
          <p>Loading…</p>
        )}
      </article>
    </div>
  );
}
export default function Gate({ venue }: { venue: string }) {
  const [id, setId] = useState("");
  const sessions = useQuery({
    queryKey: ["admin", "entry-shows", venue],
    queryFn: async () =>
      (
        await api<{ items: Session[] }>(
          "/admin/shows" + (venue ? "?venue_id=" + venue : ""),
        )
      ).items,
  });
  const list = (sessions.data || [])
    .filter(
      (s) => s.status === "SCHEDULED" && Date.parse(s.ends_at) > Date.now(),
    )
    .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at));
  const show = list.find((s) => String(s.id) === id);
  return (
    <>
      <div className="line">
        <ScanLine />
        <h1>Check-in</h1>
      </div>
      <label>
        Show
        <select aria-label="Show" value={id} onChange={(e) => setId(e.target.value)}>
          <option value="">Select a show</option>
          {list.map((s) => (
            <option value={s.id} key={s.id}>
              {s.event_title} · {s.venue.name} · {s.auditorium.name} ·{" "}
              {time(s.starts_at)}
            </option>
          ))}
        </select>
      </label>
      {show ? (
        <Reader key={show.id} show={show} />
      ) : (
        <p className="empty-state">
          {sessions.isError
            ? "Could not load shows."
            : sessions.isLoading
              ? "Loading shows…"
              : list.length
                ? "Choose a show to scan tickets and track attendance."
                : "No scheduled shows."}
        </p>
      )}
    </>
  );
}
