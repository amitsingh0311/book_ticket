import {
  Breakdown,
  SeatMap,
  totalPaise,
  tierName,
  type Place as Seat,
} from "./Seats";
import "@fontsource-variable/inter";
import { Brand, Poster, Skyline } from "./Art";
import { MapPin, Search, ArrowRight, Clock3, X } from "lucide-react";
import { BrowserRouter, Routes, Route, Link, useMatch } from "react-router-dom";
import { lazy, Suspense } from "react";
import { payBooking } from "./checkout";
import { StrictMode, useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import { io } from "socket.io-client";
import { api } from "./api";
import {
  remainingHoldSeconds,
  refundPending,
  type Refund,
} from "./bookingState";
import "./style.css";
import { ForYou, useFeed, SaveEvent } from "./ForYou";
const Wallet = lazy(() => import("./Wallet"));
const Admin = lazy(() => import("./Admin"));
type EventItem = {
  poster_url?: string;
  id: number;
  title: string;
  description: string;
  category: string;
  language: string;
  duration_minutes: number;
};
type Show = {
  event_id: number;
  booking_opens_at: string;
  booking_closes_at: string;
  id: number;
  event_title: string;
  starts_at: string;
  venue: { name: string; city: string };
  auditorium: { name: string };
};
type Quote = {
  coupon: string;
  discount: string;
  amount: string;
  locked: boolean;
};
type Hold = {
  quote?: Quote;
  show_id: number;
  show_seat_ids: number[];
  status: string;
  hold_id: string;
  total: string;
  expires_at: string;
};
export type Booking = {
  coupon?: string;
  discount?: string;
  show: {
    event_id: number;
    title: string;
    poster_url?: string;
    category: string;
    venue: string;
    city: string;
    address: string;
    auditorium: string;
    starts_at: string;
    ends_at: string;
    timezone: string;
  };
  cancellable: boolean;
  retry_until?: string;
  resume_hold_id?: string;
  refunds?: Refund[];
  booking_id: string;
  booking_reference: string;
  status: string;
  amount: string;
  show_id: number;
  items: { seat_label: string; ticket_code?: string; admitted_at?: string }[];
};
type AuthResponse = {
  access_token: string;
  refresh_token: string;
  user: { email: string; full_name: string; role: string };
};
type AuthMode =
  | "signin"
  | "register"
  | "forgot"
  | "check-email"
  | "set-password"
  | "reset-password";

const formatDate = (value: string) =>
  new Date(value).toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short",
  });

function App() {
  const wallet = useMatch("/bookings/:id?");
  const eventId = useMatch("/events/:id")?.params.id;
  const [retry, setRetry] = useState(0);
  const [reservationShow, setReservationShow] = useState<Show | null>(null);
  const [receipt, setReceipt] = useState<{
    booking: Booking;
    show: Show;
  } | null>(null);
  const [day, setDay] = useState("");
  const [place, setPlace] = useState("");

  const [events, setEvents] = useState<EventItem[]>([]);
  const [cities, setCities] = useState<string[]>([]);
  const [city, setCity] = useState("");
  const [event, setEvent] = useState<EventItem | null>(null);
  const [shows, setShows] = useState<Show[]>([]);
  const [showId, setShowId] = useState<number | null>(null);
  const [seats, setSeats] = useState<Seat[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [hold, updateHold] = useState<Hold | null>(null);
  const [code, setCode] = useState("");
  const [offerError, setOfferError] = useState("");
  const setHold = (value: Hold | null) => {
    if (value) sessionStorage.setItem("activeHold", value.hold_id);
    else sessionStorage.removeItem("activeHold");
    setCode("");
    setOfferError("");
    updateHold(value);
  };

  const [bookings, setBookings] = useState<Booking[]>([]);
  const [search, setSearch] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [authMode, setAuthMode] = useState<AuthMode>(() => {
    const action = new URLSearchParams(window.location.search).get("action");
    return action === "set-password" || action === "reset-password"
      ? action
      : "signin";
  });
  const [authToken] = useState(
    () => new URLSearchParams(window.location.search).get("token") ?? "",
  );
  const [authError, setAuthError] = useState("");
  const [authNotice, setAuthNotice] = useState("");
  const [userName, setUserName] = useState("your account");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [eventsLoading, setEventsLoading] = useState(true);
  const [showsLoading, setShowsLoading] = useState(false);
  const [showsError, setShowsError] = useState("");
  const [seatsLoading, setSeatsLoading] = useState(false);
  const [seatsError, setSeatsError] = useState("");
  const [remainingSeconds, setRemainingSeconds] = useState<number | null>(null);
  const [loggedIn, setLoggedIn] = useState(
    Boolean(localStorage.getItem("access_token")),
  );
  const personal = !!useMatch("/for-you");
  const feed = useFeed(loggedIn, personal, receipt?.booking.booking_id);
  const [userRole, setUserRole] = useState("");

  const loadEvents = async (query = search, selectedCity = city) => {
    setCategory("");
    setEventsLoading(true);
    try {
      setEvents(
        (
          await api<{ items: EventItem[] }>(
            `/events?page=1&page_size=20&search=${encodeURIComponent(query)}&city=${encodeURIComponent(selectedCity)}`,
          )
        ).items,
      );
    } catch (e) {
      setEvents([]);
      setMessage((e as Error).message);
    } finally {
      setEventsLoading(false);
    }
  };
  const loadCities = async () => {
    try {
      setCities((await api<{ items: string[] }>("/cities")).items);
    } catch {
      setCities([]);
    }
  };
  const seatRequest = useRef(0);
  const loadSeats = async (id: number, preserveSelection = false) => {
    const request = ++seatRequest.current;
    setSeatsLoading(true);
    setSeatsError("");
    try {
      const items = (await api<{ items: Seat[] }>(`/shows/${id}/seats`)).items;
      if (request !== seatRequest.current) return;
      setSeats(items);
      if (!sessionStorage.getItem("activeHold") && !preserveSelection) {
        setSelected((current) => {
          const available = new Set(
            items
              .filter((seat) => seat.status === "AVAILABLE")
              .map((seat) => seat.show_seat_id),
          );
          const next = current.filter((seatId) => available.has(seatId));
          if (next.length !== current.length)
            setMessage(
              "Seat availability changed. Unavailable selections were removed.",
            );
          return next;
        });
      }
    } catch (e) {
      if (request !== seatRequest.current) return;
      setSeats([]);
      setSeatsError((e as Error).message);
    } finally {
      if (request === seatRequest.current) setSeatsLoading(false);
    }
  };
  const loadBookings = async () => {
    if (!localStorage.getItem("access_token")) return;
    try {
      setBookings((await api<{ items: Booking[] }>("/bookings")).items);
    } catch (e) {
      setMessage((e as Error).message);
    }
  };
  const waitForBooking = async (bookingId: string) => {
    let latest: Booking | null = null;
    for (let attempt = 0; attempt < 40; attempt += 1) {
      latest = await api<Booking>(`/bookings/${bookingId}`);
      if (latest.status !== "PENDING_PAYMENT") return latest;
      await new Promise((resolve) => window.setTimeout(resolve, 500));
    }
    return latest;
  };
  const loadCurrentUser = async () => {
    if (!localStorage.getItem("access_token")) return;
    try {
      const result = await api<{ user: { full_name: string; role: string } }>(
        "/users/me",
      );
      setUserName(result.user.full_name);
      setUserRole(result.user.role);
    } catch {
      setUserRole("");
    }
  };

  useEffect(() => {
    const handleExpired = () => {
      setLoggedIn(false);
      setUserRole("");
      setReceipt(null);
      setBookings([]);
      setHold(null);
      setSelected([]);
      setMessage(
        "Your session expired. Please sign in again before holding seats.",
      );
    };
    const action = new URLSearchParams(window.location.search).get("action");
    if (action === "set-password" || action === "reset-password") {
      localStorage.removeItem("access_token");
      localStorage.removeItem("refresh_token");
      setLoggedIn(false);
    }
    window.addEventListener("auth:expired", handleExpired);
    void loadEvents("");
    void loadCities();
    void loadBookings();
    void loadCurrentUser();
    if (action)
      window.setTimeout(
        () =>
          document
            .getElementById("account")
            ?.scrollIntoView({ behavior: "smooth" }),
        120,
      );
    return () => window.removeEventListener("auth:expired", handleExpired);
  }, []);
  useEffect(() => {
    if (!hold) {
      setRemainingSeconds(null);
      return;
    }
    const update = () => {
      const seconds = remainingHoldSeconds(hold.expires_at);
      setRemainingSeconds(seconds);
      if (seconds === 0) {
        setHold(null);
        setSelected([]);
        setMessage("Your hold expired. The seat map was reloaded.");
        if (showId !== null) void loadSeats(showId);
      }
    };
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, [hold, showId]);
  useEffect(() => {
    if (showId === null) return;
    void loadSeats(showId);
    const socket = io(
      import.meta.env.VITE_SOCKET_URL ?? "http://localhost:5000",
      { reconnection: true, transports: ["polling"] },
    );
    socket.on("connect", () => {
      socket.emit("join_show", showId);
      void loadSeats(showId, true);
    });
    socket.on("SEAT_STATUS_CHANGED", () => void loadSeats(showId));
    return () => {
      seatRequest.current++;
      socket.emit("leave_show", showId);
      socket.close();
    };
  }, [showId]);

  const switchAuthMode = (mode: AuthMode) => {
    setAuthMode(mode);
    setAuthError("");
    setAuthNotice("");
  };
  const authenticate = async () => {
    setAuthError("");
    setAuthNotice("");
    if (
      ["signin", "register", "forgot", "check-email"].includes(authMode) &&
      !email.trim()
    ) {
      setAuthError("Enter your email address.");
      return;
    }
    if (
      ["signin", "register", "forgot", "check-email"].includes(authMode) &&
      !/^\S+@\S+\.\S+$/.test(email.trim())
    ) {
      setAuthError("Enter a valid email address, such as name@example.com.");
      return;
    }
    if (authMode === "register" && fullName.trim().length < 2) {
      setAuthError("Enter your full name (at least 2 characters).");
      return;
    }
    if (authMode === "signin" && !password) {
      setAuthError("Enter your password.");
      return;
    }
    if (authMode === "set-password" || authMode === "reset-password") {
      if (!authToken) {
        setAuthError(
          "This link is missing its security token. Request a fresh email link.",
        );
        return;
      }
      if (password.length < 10) {
        setAuthError("Use at least 10 characters for your password.");
        return;
      }
      if (password !== confirmPassword) {
        setAuthError("Those passwords don’t match yet.");
        return;
      }
    }
    setBusy(true);
    try {
      if (authMode === "register") {
        const result = await api<{ message: string }>("/auth/register", {
          method: "POST",
          body: JSON.stringify({ email, full_name: fullName }),
        });
        setAuthNotice(result.message);
        switchAuthMode("check-email");
        setAuthNotice(result.message);
        return;
      }
      if (authMode === "forgot") {
        const result = await api<{ message: string }>(
          "/auth/password-reset/request",
          { method: "POST", body: JSON.stringify({ email }) },
        );
        setAuthNotice(result.message);
        return;
      }
      if (authMode === "check-email") {
        const result = await api<{ message: string }>(
          "/auth/verification/resend",
          { method: "POST", body: JSON.stringify({ email }) },
        );
        setAuthNotice(result.message);
        return;
      }
      if (authMode === "set-password") {
        const result = await api<AuthResponse>("/auth/set-password", {
          method: "POST",
          body: JSON.stringify({ token: authToken, password }),
        });
        localStorage.setItem("access_token", result.access_token);
        localStorage.setItem("refresh_token", result.refresh_token);
        setUserName(result.user.full_name);
        setUserRole(result.user.role);
        setLoggedIn(true);
        setMessage("Your email is verified and your account is ready.");
        window.history.replaceState({}, "", window.location.pathname);
        await loadBookings();
        return;
      }
      if (authMode === "reset-password") {
        const result = await api<{ message: string }>(
          "/auth/password-reset/confirm",
          {
            method: "POST",
            body: JSON.stringify({ token: authToken, password }),
          },
        );
        window.history.replaceState({}, "", window.location.pathname);
        setPassword("");
        setConfirmPassword("");
        switchAuthMode("signin");
        setAuthNotice(result.message);
        return;
      }
      const result = await api<AuthResponse>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      localStorage.setItem("access_token", result.access_token);
      localStorage.setItem("refresh_token", result.refresh_token);
      setUserName(result.user.full_name);
      setUserRole(result.user.role);
      setLoggedIn(true);
      setMessage(`Welcome back, ${result.user.full_name}.`);
      if (showId !== null) jump("seating");
      await loadBookings();
    } catch (e) {
      setAuthError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const releaseBeforeSwitch = async () => {
    if (busy) return false;
    if (!hold) return true;
    setBusy(true);
    try {
      await api(`/holds/${hold.hold_id}`, { method: "DELETE" });
      setHold(null);
      return true;
    } catch {
      setMessage("Could not release your reservation. Try again.");
      return false;
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    const id = sessionStorage.getItem("activeHold");
    if (!id || !loggedIn) return;
    let cancelled = false;
    void api<Hold>(`/holds/${id}`)
      .then(async (saved) => {
        if (cancelled || sessionStorage.getItem("activeHold") !== id) return;
        if (
          saved.status !== "ACTIVE" ||
          remainingHoldSeconds(saved.expires_at) <= 0
        ) {
          setHold(null);
          return;
        }
        const { show } = await api<{ show: Show }>(`/shows/${saved.show_id}`);
        if (cancelled || sessionStorage.getItem("activeHold") !== id) return;
        setReservationShow(show);
        setShowId(saved.show_id);
        setSelected(saved.show_seat_ids);
        setHold(saved);
        setMessage("Your reservation was restored. You can resume checkout.");
      })
      .catch(() => {
        if (!cancelled)
          setMessage(
            "Could not restore your reservation. Check your bookings.",
          );
      });
    return () => {
      cancelled = true;
    };
  }, [loggedIn]);
  useEffect(() => {
    let stale = false;
    setDay("");
    setPlace("");
    setShows([]);
    setEvent(null);
    setShowsError("");
    setReceipt(null);
    if (!sessionStorage.getItem("activeHold")) {
      setShowId(null);
      setSelected([]);
      setSeats([]);
    }
    if (!eventId) {
      if (window.location.hash === "#explore") jump("explore");
      return;
    }
    window.scrollTo(0, 0);
    setShowsLoading(true);
    if (!/^\d+$/.test(eventId)) {
      setShowsError("Event not found.");
      setShowsLoading(false);
      return;
    }
    api<{ event: EventItem; items: Show[] }>(`/events/${eventId}/shows`)
      .then((result) => {
        if (stale) return;
        setEvent(result.event);
        setShows(
          result.items.filter((s) => Date.parse(s.starts_at) > Date.now()),
        );
        document.title = result.event.title + " | Tonight";
      })
      .catch((e) => {
        if (!stale) setShowsError(e.message);
      })
      .finally(() => {
        if (!stale) setShowsLoading(false);
      });
    return () => {
      stale = true;
      document.title = "Tonight | Events and tickets";
    };
  }, [eventId, retry]);
  const selectShow = async (id: number) => {
    if (showId === id || !(await releaseBeforeSwitch())) return;
    setSeats([]);
    setShowId(id);
    setSelected([]);
    setHold(null);
    setMessage("");
    jump("seating");
  };
  const createHold = async () => {
    if (
      showId === null ||
      !selected.length ||
      picked.length !== selected.length
    )
      return;
    setBusy(true);
    try {
      const result = await api<Hold>(`/shows/${showId}/holds`, {
        method: "POST",
        headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({
          show_seat_ids: selected,
          expected_total: (totalPaise(picked) / 100).toFixed(2),
        }),
      });
      setReservationShow(currentShow ?? null);
      setHold(result);
      jump("seating");
      setMessage("");
      await loadSeats(showId, true);
    } catch (e) {
      setSelected([]);
      setMessage(
        `Could not hold those seats: ${(e as Error).message} Please choose the seats marked Available and try again.`,
      );
      await loadSeats(showId);
    } finally {
      setBusy(false);
    }
  };
  const applyOffer = async () => {
    if (!hold || busy || !code.trim()) return;
    setBusy(true);
    setOfferError("");
    try {
      const quote = await api<Quote>("/bookings/quote", {
        method: "POST",
        body: JSON.stringify({ hold_id: hold.hold_id, coupon: code.trim() }),
      });
      updateHold((h) => (h?.hold_id === hold.hold_id ? { ...h, quote } : h));
      setCode("");
    } catch (e) {
      setOfferError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const checkout = async () => {
    if (!hold || busy) return;
    setBusy(true);
    try {
      const booking = await api<Booking>("/bookings", {
        method: "POST",
        headers: { "Idempotency-Key": `booking-${hold.hold_id}` },
        body: JSON.stringify({
          hold_id: hold.hold_id,
          coupon: hold.quote?.coupon ?? "",
        }),
      });
      updateHold((h) =>
        h?.hold_id === hold.hold_id
          ? {
              ...h,
              quote: {
                coupon: booking.coupon ?? "",
                discount: booking.discount ?? "0",
                amount: booking.amount,
                locked: true,
              },
            }
          : h,
      );
      if (booking.status === "PENDING_PAYMENT")
        await payBooking(booking.booking_id);
      const finalBooking = await waitForBooking(booking.booking_id);
      setHold(null);
      setSelected([]);
      if (finalBooking?.status === "CONFIRMED" && currentShow) {
        setReceipt({ booking: finalBooking, show: currentShow });
        setShowId(null);
        setMessage("");
        window.scrollTo(0, 0);
      } else if (finalBooking?.status === "PAYMENT_FAILED")
        setMessage("Payment failed. The booking was not confirmed.");
      else if (finalBooking?.status === "EXPIRED")
        setMessage(
          "The hold expired before confirmation. Check Your bookings for refund updates.",
        );
      else
        setMessage(
          "Confirmation is pending. Check My bookings before trying another payment.",
        );
      if (showId !== null && finalBooking?.status !== "CONFIRMED")
        await loadSeats(showId);
      await loadBookings();
    } catch (e) {
      setMessage((e as Error).message);
      await loadBookings();
    } finally {
      setBusy(false);
    }
  };
  const trackingRefund =
    loggedIn &&
    (!!wallet || bookings.some((b) => b.refunds?.some(refundPending)));
  useEffect(() => {
    if (!trackingRefund) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) void loadBookings();
    }, 10000);
    return () => window.clearInterval(timer);
  }, [trackingRefund]);

  const cancelBooking = async (bookingId: string) => {
    setBusy(true);
    try {
      await api(`/bookings/${bookingId}/cancel`, { method: "POST" });
      if (receipt?.booking.booking_id === bookingId) setReceipt(null);
      setMessage(
        "Booking cancelled and seats released. Track your refund in Your bookings.",
      );
      await loadBookings();
      if (showId) await loadSeats(showId);
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const logout = () => {
    setReceipt(null);
    localStorage.removeItem("access_token");
    localStorage.removeItem("refresh_token");
    setLoggedIn(false);
    setBookings([]);
    setHold(null);
    setSelected([]);
    setUserName("your account");
    setUserRole("");
    setMessage("You are signed out. Browse events or sign in to book seats.");
  };
  const currentShow =
    shows.find((show) => show.id === showId) ??
    (reservationShow?.id === showId ? reservationShow : undefined);
  const active = eventId && Number(eventId) === currentShow?.event_id;
  const showDay = (show: Show) =>
    new Date(show.starts_at).toLocaleDateString("en-IN", {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  const dates = [...new Set(shows.map(showDay))];
  const filtered = shows.filter(
    (s) => (!day || showDay(s) === day) && (!place || s.venue.city === place),
  );

  const [category, setCategory] = useState("");
  const visible = events.filter(
    (item) => !category || item.category === category,
  );
  const picked = seats.filter((s) => selected.includes(s.show_seat_id));
  const jump = (id: string) =>
    requestAnimationFrame(() =>
      document
        .getElementById(id)
        ?.scrollIntoView({ behavior: "smooth", block: "start" }),
    );
  return (
    <main className="app-shell">
      <header className="mast">
        <Brand />
        <a href="/#explore">Discover</a>
        {["SUPER_ADMIN", "VENUE_ADMIN"].includes(userRole) && (
          <a href="/admin">Admin workspace</a>
        )}
        {loggedIn ? (
          <>
            <a className="me-link" href="/for-you">
              For you {feed.unread > 0 && <b>{feed.unread}</b>}
            </a>
            <a href="/bookings">My bookings</a>
            <button className="ghost" title={userName} onClick={logout}>
              Sign out
            </button>
          </>
        ) : (
          <a className="signin" href="#account">
            Sign in
          </a>
        )}
      </header>
      {message && (
        <div className="notification" role="status">
          {message}
          <button
            className="text-button"
            aria-label="Dismiss"
            onClick={() => setMessage("")}
          >
            <X size={18} />
          </button>
        </div>
      )}
      {hold && !active && currentShow && (
        <Link className="resume" to={"/events/" + currentShow.event_id}>
          Resume checkout · {currentShow.event_title} <ArrowRight size={18} />
        </Link>
      )}
      {personal && loggedIn && <ForYou state={feed} />}
      {!personal &&
        !wallet &&
        (!eventId ? (
          <>
            <section className="hero">
              <Skyline />
              <div>
                <p className="eyebrow">Tonight / City guide</p>
                <h1>
                  Find your next
                  <br />
                  night out.
                </h1>
                <a href="#explore">
                  Explore events <ArrowRight size={17} />
                </a>
              </div>
            </section>
            <section className="catalogue-section" id="explore">
              <div className="section-heading">
                <h2>What’s on</h2>
                <div className="search">
                  <MapPin size={18} />
                  <select
                    aria-label="Filter by city"
                    value={city}
                    onChange={(e) => {
                      setCity(e.target.value);
                      void loadEvents(search, e.target.value);
                    }}
                  >
                    <option value="">All cities</option>
                    {cities.map((item) => (
                      <option key={item} value={item}>
                        {item}
                      </option>
                    ))}
                  </select>
                  <Search size={18} />
                  <input
                    aria-label="Search events"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void loadEvents(search, city);
                    }}
                    placeholder="Search events"
                  />
                  <button onClick={() => void loadEvents(search, city)}>
                    Search
                  </button>
                </div>
              </div>
              {events.length > 0 && (
                <div className="categories">
                  {["", ...new Set(events.map((e) => e.category))].map((c) => (
                    <button
                      key={c}
                      aria-label={
                        c
                          ? c[0].toUpperCase() + c.slice(1).toLowerCase()
                          : "All events"
                      }
                      aria-pressed={category === c}
                      onClick={() => setCategory(c)}
                    >
                      {c ? c.toLowerCase() : "All events"}
                    </button>
                  ))}
                </div>
              )}
              {eventsLoading ? (
                <p className="inline-status">Loading events…</p>
              ) : events.length ? (
                <div className="event-grid">
                  {visible.map((item) => (
                    <Link
                      className="event-card"
                      key={item.id}
                      to={"/events/" + item.id}
                    >
                      <Poster
                        key={item.poster_url}
                        url={item.poster_url}
                        category={item.category}
                      />
                      <h3>{item.title}</h3>
                      <p>{item.description}</p>
                      <small className="event-meta">
                        <Clock3 size={14} />
                        {item.language} · {item.duration_minutes} min
                      </small>
                    </Link>
                  ))}
                </div>
              ) : (
                <p className="empty-state">
                  No active events found. Try another search.
                </p>
              )}
            </section>
          </>
        ) : (
          <>
            <div className="journey">
              <Link to="/#explore">← All events</Link>
              <ol>
                {["Showtime", "Seats", "Review", "Confirmed"].map(
                  (label, i) => {
                    const step = receipt ? 3 : active ? (hold ? 2 : 1) : 0;
                    return (
                      <li
                        key={label}
                        aria-current={step === i ? "step" : undefined}
                        className={step >= i ? "done" : ""}
                      >
                        <b>{step > i ? "✓" : i + 1}</b>
                        {label}
                      </li>
                    );
                  },
                )}
              </ol>
            </div>
            {receipt ? (
              <section className="receipt">
                <span className="success-check">✓</span>
                <h1>Booking confirmed</h1>
                <p className="muted">
                  Booking reference · {receipt.booking.booking_reference}
                </p>
                <div className="stub">
                  <h2>{receipt.show.event_title}</h2>
                  <p>{formatDate(receipt.show.starts_at)}</p>
                  <p>
                    {receipt.show.venue.name} · {receipt.show.auditorium.name}
                  </p>
                  <div className="price-row">
                    <strong>
                      {receipt.booking.items
                        .map((item) => item.seat_label)
                        .join(", ")}
                    </strong>
                    <strong>₹{receipt.booking.amount}</strong>
                  </div>
                </div>
                <a
                  className="signin"
                  href={"/bookings/" + receipt.booking.booking_id}
                >
                  View my bookings
                </a>
              </section>
            ) : (
              !active &&
              (showsError ? (
                <p className="empty-state">
                  {showsError}{" "}
                  <button onClick={() => setRetry(retry + 1)}>Retry</button>
                </p>
              ) : showsLoading || !event ? (
                <p className="inline-status">Loading event…</p>
              ) : (
                <>
                  <section className="feature">
                    <Poster
                      key={event.poster_url}
                      category={event.category}
                      url={event.poster_url}
                    />
                    <div>
                      <p className="eyebrow">{event.category}</p>
                      <h1>{event.title}</h1>
                      <strong>
                        <Clock3 size={16} /> {event.duration_minutes} min ·{" "}
                        {event.language}
                      </strong>
                      <p>{event.description}</p>
                      <a className="signin" href="#times">
                        View showtimes <ArrowRight size={17} />
                      </a>
                      {loggedIn && <SaveEvent id={event.id} state={feed} />}
                      {loggedIn && feed.error && (
                        <p role="alert">{feed.error}</p>
                      )}
                    </div>
                  </section>
                  <section id="times">
                    <div className="section-heading">
                      <h2>Showtimes</h2>
                      <select
                        aria-label="Show city"
                        value={place}
                        onChange={(e) => setPlace(e.target.value)}
                      >
                        <option value="">All cities</option>
                        {[...new Set(shows.map((s) => s.venue.city))].map(
                          (c) => (
                            <option key={c}>{c}</option>
                          ),
                        )}
                      </select>
                    </div>
                    <div className="categories">
                      {["", ...dates].map((d) => (
                        <button
                          key={d}
                          aria-pressed={day === d}
                          onClick={() => setDay(d)}
                        >
                          {d ? d.replace(/,? \d{4}$/, "") : "All dates"}
                        </button>
                      ))}
                    </div>
                    {filtered.map((s) => {
                      const availability =
                        Date.parse(s.booking_closes_at) <= Date.now()
                          ? "Booking closed"
                          : Date.parse(s.booking_opens_at) > Date.now()
                            ? "Opens " + formatDate(s.booking_opens_at)
                            : "Choose seats";
                      return (
                        <div className="session" key={s.id}>
                          <div>
                            <strong>{s.venue.name}</strong>
                            <p>
                              {s.venue.city} · {s.auditorium.name}
                            </p>
                          </div>
                          <strong>{formatDate(s.starts_at)}</strong>
                          <button
                            disabled={
                              busy || !!hold || availability !== "Choose seats"
                            }
                            onClick={() => selectShow(s.id)}
                          >
                            {availability}
                          </button>
                        </div>
                      );
                    })}
                    {!filtered.length && (
                      <p className="empty-state">
                        No showtimes available for this selection.
                      </p>
                    )}
                  </section>
                </>
              ))
            )}
          </>
        ))}
      {active && currentShow && showId !== null && (
        <section id="seating" className="booking-layout">
          {hold ? (
            <article className="seat-card review">
              <p className="eyebrow">Reservation</p>
              <h2>Review your booking</h2>
              <h3>{currentShow.event_title}</h3>
              <p>{formatDate(currentShow.starts_at)}</p>
              <p>
                {currentShow.venue.name}, {currentShow.venue.city} ·{" "}
                {currentShow.auditorium.name}
              </p>
              {seatsError && (
                <p role="alert">
                  {seatsError}{" "}
                  <button
                    className="text-button"
                    onClick={() => void loadSeats(showId, true)}
                  >
                    Retry
                  </button>
                </p>
              )}
              {picked.map((s) => (
                <div className="price-row" key={s.show_seat_id}>
                  <span>
                    Seat {s.row_label}
                    {s.seat_number} · {tierName(s.category)}
                    {s.accessible ? " · Accessible" : ""}
                  </span>
                  <strong>₹{s.price}</strong>
                </div>
              ))}
              <button
                className="ghost"
                disabled={busy}
                onClick={async () => {
                  if (await releaseBeforeSwitch()) {
                    setSelected([]);
                    await loadSeats(showId);
                  }
                }}
              >
                Release seats and choose again
              </button>
            </article>
          ) : (
            <div className="seat-card">
              <button
                className="text-button change-time"
                disabled={busy}
                onClick={() => {
                  setShowId(null);
                  setSelected([]);
                  jump("times");
                }}
              >
                ← Change showtime
              </button>
              <div className="section-heading">
                <div>
                  <p className="eyebrow">{currentShow?.venue.city}</p>
                  <h2>Choose your seats</h2>
                </div>
              </div>
              {seatsLoading && !seats.length ? (
                <div className="seat-placeholder">
                  Loading the live seat map…
                </div>
              ) : seatsError ? (
                <div className="seat-placeholder error-state">
                  {seatsError}
                  <button
                    className="text-button"
                    onClick={() => void loadSeats(showId)}
                  >
                    Retry
                  </button>
                </div>
              ) : seats.length ? (
                <SeatMap
                  seats={seats}
                  selected={selected}
                  toggle={(id) =>
                    setSelected((prev) =>
                      prev.includes(id)
                        ? prev.filter((s) => s !== id)
                        : prev.length < 10
                          ? [...prev, id]
                          : prev,
                    )
                  }
                />
              ) : (
                <div className="seat-placeholder">
                  No seats are configured for this show.
                </div>
              )}
              <p className="seat-help">
                {seats.length
                  ? `${selected.length}/10 selected · Choose up to ten seats`
                  : "Select a showtime to load seats."}
              </p>
            </div>
          )}
          <aside className="checkout-card">
            <p className="eyebrow">YOUR ORDER</p>
            <h2>
              {selected.length
                ? `${selected.length} seat${selected.length > 1 ? "s" : ""}`
                : "No seats yet"}
            </h2>
            <p className="muted">
              {currentShow.event_title}{" "}
              {currentShow &&
                ` · ${currentShow.venue.name} · ${formatDate(currentShow.starts_at)}`}
            </p>
            {picked.length > 0 && (
              <p>{picked.map((s) => s.row_label + s.seat_number).join(", ")}</p>
            )}
            {picked.length > 0 && <Breakdown items={picked} />}
            {!hold && picked.length > 0 && (
              <div className="price-row">
                <span>Subtotal</span>
                <strong>
                  ₹
                  {(totalPaise(picked) / 100).toLocaleString("en-IN", {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  })}
                </strong>
              </div>
            )}
            {hold ? (
              <>
                {hold.quote?.coupon ? (
                  <div className="coupon-summary">
                    <div className="price-row">
                      <span>Subtotal</span>
                      <strong>&#8377;{hold.total}</strong>
                    </div>
                    <div className="price-row">
                      <strong>{hold.quote.coupon}</strong>
                      <span>-&#8377;{hold.quote.discount}</span>
                    </div>
                    {!hold.quote.locked && (
                      <button
                        disabled={busy}
                        onClick={() => {
                          updateHold({ ...hold, quote: undefined });
                          setOfferError("");
                        }}
                      >
                        Remove code
                      </button>
                    )}
                  </div>
                ) : (
                  !hold.quote?.locked && (
                    <div className="coupon-entry">
                      <input
                        aria-label="Promo code"
                        placeholder="Promo code"
                        maxLength={24}
                        disabled={busy}
                        value={code}
                        onChange={(e) => {
                          setCode(e.target.value.toUpperCase());
                          setOfferError("");
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") void applyOffer();
                        }}
                      />
                      <button
                        disabled={busy || !code.trim()}
                        onClick={() => void applyOffer()}
                      >
                        Apply
                      </button>
                    </div>
                  )
                )}
                {offerError && <p role="alert">{offerError}</p>}
                {hold.quote?.locked && (
                  <small>Checkout started. Your total is locked.</small>
                )}
                <div className="price-row">
                  <span>Total due</span>
                  <strong>₹{hold.quote?.amount ?? hold.total}</strong>
                </div>
                <p className="hold-warning">
                  Expires in{" "}
                  <strong>
                    {remainingSeconds === null
                      ? "…"
                      : `${Math.floor(remainingSeconds / 60)}:${String(remainingSeconds % 60).padStart(2, "0")}`}
                  </strong>
                </p>
                <button
                  disabled={
                    busy ||
                    !!code.trim() ||
                    picked.length !== hold.show_seat_ids.length ||
                    remainingSeconds === 0
                  }
                  onClick={() => void checkout()}
                >
                  {busy ? "Confirming…" : "Pay and confirm"}
                </button>
              </>
            ) : !loggedIn ? (
              <a href="#account" className="signin">
                Sign in to reserve
              </a>
            ) : (
              <button
                disabled={!selected.length || busy || seatsLoading}
                onClick={() => void createHold()}
              >
                {busy ? "Holding…" : "Reserve and review"}
              </button>
            )}
          </aside>
        </section>
      )}
      {!loggedIn ? (
        <section id="account" className="auth-card">
          <div className="auth-intro">
            <p className="eyebrow">YOUR TONIGHT ACCOUNT</p>
            <h2>
              {authMode === "signin"
                ? "Welcome back."
                : authMode === "register"
                  ? "Create your account."
                  : authMode === "check-email"
                    ? "Check your inbox."
                    : authMode === "forgot"
                      ? "Let’s get you back in."
                      : authMode === "set-password"
                        ? "Set your password."
                        : "Choose a new password."}
            </h2>
            <p className="muted">
              {authMode === "signin"
                ? "Sign in to reserve seats and keep every booking together."
                : authMode === "register"
                  ? "Create your account in two quick steps. We’ll email you a secure password setup link."
                  : authMode === "check-email"
                    ? "We have sent a secure link if this address can be registered. Open it to choose a password."
                    : authMode === "forgot"
                      ? "Enter the email on your account and we will send a private reset link."
                      : authMode === "set-password"
                        ? "Choose a password to finish verifying your email and activate your account."
                        : "Choose a new password. Other sessions must sign in again; existing access tokens expire shortly."}
            </p>
            {(authMode === "signin" || authMode === "register") && (
              <div className="auth-switch">
                <button
                  type="button"
                  className={authMode === "signin" ? "switch-active" : "ghost"}
                  onClick={() => switchAuthMode("signin")}
                >
                  Sign in
                </button>
                <button
                  type="button"
                  className={
                    authMode === "register" ? "switch-active" : "ghost"
                  }
                  onClick={() => switchAuthMode("register")}
                >
                  Create account
                </button>
              </div>
            )}
          </div>
          {authMode !== "check-email" ? (
            <form
              className="auth-form"
              noValidate
              onSubmit={(e) => {
                e.preventDefault();
                void authenticate();
              }}
            >
              {(authMode === "signin" ||
                authMode === "register" ||
                authMode === "forgot") && (
                <label className="form-field">
                  Email address
                  <input
                    type="email"
                    autoComplete="email"
                    placeholder="you@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </label>
              )}
              {authMode === "register" && (
                <label className="form-field">
                  Full name
                  <input
                    autoComplete="name"
                    placeholder="Your name"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                  />
                </label>
              )}
              {authMode === "signin" && (
                <label className="form-field">
                  Password
                  <input
                    type="password"
                    autoComplete="current-password"
                    placeholder="Your password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </label>
              )}
              {(authMode === "set-password" ||
                authMode === "reset-password") && (
                <>
                  <label className="form-field">
                    New password
                    <input
                      type="password"
                      autoComplete="new-password"
                      placeholder="At least 10 characters"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                  </label>
                  <label className="form-field">
                    Confirm password
                    <input
                      type="password"
                      autoComplete="new-password"
                      placeholder="Type it once more"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                    />
                  </label>
                </>
              )}
              {authMode === "signin" && (
                <button
                  type="button"
                  className="text-button forgot-link"
                  onClick={() => switchAuthMode("forgot")}
                >
                  Forgot password?
                </button>
              )}
              {authMode === "forgot" && (
                <button
                  type="button"
                  className="text-button forgot-link"
                  onClick={() => switchAuthMode("signin")}
                >
                  Back to sign in
                </button>
              )}
              {(authMode === "set-password" ||
                authMode === "reset-password") && (
                <p className="form-hint">
                  Use 10 or more characters. You can use a passphrase that is
                  easy for you to remember.
                </p>
              )}
              {authError && (
                <p className="auth-error" role="alert">
                  {authError}
                </p>
              )}
              {authNotice && (
                <p className="auth-notice" role="status">
                  {authNotice}
                </p>
              )}
              <button className="primary-auth" type="submit" disabled={busy}>
                {busy
                  ? "Please wait..."
                  : authMode === "signin"
                    ? "Sign in"
                    : authMode === "register"
                      ? "Send setup link"
                      : authMode === "forgot"
                        ? "Send reset link"
                        : authMode === "set-password"
                          ? "Set password and continue"
                          : "Update password"}
              </button>
            </form>
          ) : (
            <div className="auth-form email-sent">
              <span className="email-check">@</span>
              <p>
                Check your inbox and spam folder. The link expires in 30
                minutes.
              </p>
              {authError && (
                <p className="auth-error" role="alert">
                  {authError}
                </p>
              )}
              {authNotice && (
                <p className="auth-notice" role="status">
                  {authNotice}
                </p>
              )}
              <button
                type="button"
                className="primary-auth"
                disabled={busy}
                onClick={() => void authenticate()}
              >
                {busy ? "Sending..." : "Resend setup link"}
              </button>
              <button
                type="button"
                className="text-button"
                onClick={() => switchAuthMode("signin")}
              >
                Back to sign in
              </button>
            </div>
          )}
        </section>
      ) : wallet ? (
        <Suspense fallback={<p>Opening tickets…</p>}>
          <Wallet
            bookings={bookings}
            id={wallet.params.id}
            busy={busy}
            refresh={() => void loadBookings()}
            cancel={cancelBooking}
          />
        </Suspense>
      ) : null}

      <footer className="mast">
        <Brand />
        <a href="/#explore">Browse events</a>
        <a href="/admin">Staff access</a>
      </footer>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route
          path="/admin/*"
          element={
            <Suspense fallback={<p>Opening workspace...</p>}>
              <Admin />
            </Suspense>
          }
        />
        <Route path="*" element={<App />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
