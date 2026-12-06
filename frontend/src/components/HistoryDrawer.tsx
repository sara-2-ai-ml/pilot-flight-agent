import { useEffect, useState } from "react";
import { MessageSquare, Plane, Plus, Ticket, Trash2, X } from "lucide-react";
import { cancelTrip, deleteConversation, listConversations, listTrips } from "../api/client";
import { formatDate, formatMoney, formatShortDate, formatTime, pluralTravelers } from "../lib/format";
import type { ConversationListItem, ConversationStatus, TripListItem } from "../types";

type Tab = "conversations" | "trips";

type HistoryDrawerProps = {
  open: boolean;
  activeConversationId: string | null;
  onClose: () => void;
  onOpenConversation: (conversationId: string) => void;
  onNewTrip: () => void;
  onDeleted: (conversationId: string) => void;
};

const STATUS_LABEL: Record<ConversationStatus, string> = {
  booked: "Booked",
  awaiting_approval: "Waiting for you",
  flights_found: "Flights found",
  planning: "Planning",
};

function relativeTime(iso: string): string {
  const then = new Date(iso.includes("T") ? iso : iso.replace(" ", "T") + "Z").getTime();
  if (Number.isNaN(then)) return "";
  const minutes = Math.round((Date.now() - then) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return days === 1 ? "yesterday" : `${days} days ago`;
  return new Date(then).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function dateOf(value: string): string {
  return formatShortDate(value.slice(0, 10));
}

export function HistoryDrawer({
  open,
  activeConversationId,
  onClose,
  onOpenConversation,
  onNewTrip,
  onDeleted,
}: HistoryDrawerProps) {
  const [tab, setTab] = useState<Tab>("conversations");
  const [conversations, setConversations] = useState<ConversationListItem[] | null>(null);
  const [trips, setTrips] = useState<TripListItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmingCancel, setConfirmingCancel] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setError(null);
    Promise.all([listConversations(), listTrips()])
      .then(([conversationList, tripList]) => {
        if (cancelled) return;
        setConversations(conversationList);
        setTrips(tripList);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load your history.");
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const handleDelete = async (conversationId: string) => {
    try {
      await deleteConversation(conversationId);
      setConversations((items) => items?.filter((item) => item.conversation_id !== conversationId) ?? null);
      setTrips((items) => items?.filter((item) => item.conversation_id !== conversationId) ?? null);
      onDeleted(conversationId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete that conversation.");
    }
  };

  const upcoming = trips ?? [];

  const handleCancelTrip = async (bookingId: string) => {
    setCancelling(true);
    setError(null);
    try {
      const { trip } = await cancelTrip(bookingId);
      setTrips((items) => items?.map((item) => (item.booking_id === bookingId ? trip : item)) ?? null);
      setConfirmingCancel(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel that booking.");
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="history-layer" role="dialog" aria-modal="true" aria-label="Your trips and conversations">
      <button type="button" className="history-backdrop" aria-label="Close history" onClick={onClose} />
      <aside className="history-drawer">
        <header className="history-drawer__header">
          <div>
            <p className="history-drawer__eyebrow">Your travel log</p>
            <h2>History</h2>
          </div>
          <button type="button" className="history-icon-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </header>

        <button type="button" className="history-new" onClick={onNewTrip}>
          <Plus size={16} aria-hidden="true" /> Plan a new trip
        </button>

        <div className="history-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "conversations"}
            className={tab === "conversations" ? "is-active" : ""}
            onClick={() => setTab("conversations")}
          >
            <MessageSquare size={14} aria-hidden="true" /> Conversations
            {conversations && <span className="history-count">{conversations.length}</span>}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "trips"}
            className={tab === "trips" ? "is-active" : ""}
            onClick={() => setTab("trips")}
          >
            <Ticket size={14} aria-hidden="true" /> My trips
            {trips && <span className="history-count">{trips.length}</span>}
          </button>
        </div>

        {error && <p className="history-error">{error}</p>}

        <div className="history-list">
          {tab === "conversations" &&
            (conversations === null ? (
              <p className="history-empty">Loading…</p>
            ) : conversations.length === 0 ? (
              <p className="history-empty">No conversations yet. Tell Pilot where you'd like to go.</p>
            ) : (
              conversations.map((item) => (
                <div
                  key={item.conversation_id}
                  className={`history-item ${item.conversation_id === activeConversationId ? "is-current" : ""}`}
                >
                  <button
                    type="button"
                    className="history-item__main"
                    onClick={() => onOpenConversation(item.conversation_id)}
                  >
                    <span className="history-item__title">{item.title}</span>
                    <span className="history-item__meta">
                      <span className={`history-status history-status--${item.status}`}>
                        {STATUS_LABEL[item.status]}
                      </span>
                      {item.subtitle && <span>{formatDate(item.subtitle.slice(0, 10))}</span>}
                      <span>{relativeTime(item.updated_at)}</span>
                    </span>
                  </button>
                  <button
                    type="button"
                    className="history-icon-btn history-item__delete"
                    onClick={() => handleDelete(item.conversation_id)}
                    aria-label={`Delete ${item.title}`}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              ))
            ))}

          {tab === "trips" &&
            (trips === null ? (
              <p className="history-empty">Loading…</p>
            ) : upcoming.length === 0 ? (
              <p className="history-empty">No bookings yet. Once you confirm a flight, it shows up here.</p>
            ) : (
              upcoming.map((trip) => {
                const cancelled = trip.status === "cancelled";
                const names = trip.passengers?.length ? trip.passengers : [trip.passenger];
                const total = formatMoney(trip.total_price, trip.currency);
                return (
                  <div key={trip.booking_id} className={`trip-ticket ${cancelled ? "is-cancelled" : ""}`}>
                    <button
                      type="button"
                      className="trip-ticket__open"
                      onClick={() => onOpenConversation(trip.conversation_id)}
                      aria-label={`Open the conversation for ${trip.origin} to ${trip.destination}`}
                    >
                      <span className="trip-ticket__route">
                        <strong>{trip.origin}</strong>
                        <Plane size={14} aria-hidden="true" />
                        <strong>{trip.destination}</strong>
                        {trip.return_flight_id && <small className="trip-ticket__rt">return</small>}
                        {cancelled && <small className="trip-ticket__status">Cancelled</small>}
                      </span>
                      <span className="trip-ticket__cities">
                        {(trip.origin_city ?? trip.origin) + " → " + (trip.destination_city ?? trip.destination)}
                      </span>
                      <span className="trip-ticket__row">
                        <span>Out · {dateOf(trip.departure_time)}</span>
                        <span>
                          {formatTime(trip.departure_time)} → {formatTime(trip.arrival_time)}
                        </span>
                        <span>{trip.flight_id}</span>
                      </span>
                      {trip.return_flight_id && trip.return_departure_time && (
                        <span className="trip-ticket__row trip-ticket__row--back">
                          <span>Back · {dateOf(trip.return_departure_time)}</span>
                          <span>
                            {formatTime(trip.return_departure_time)} → {formatTime(trip.return_arrival_time ?? "")}
                          </span>
                          <span>{trip.return_flight_id}</span>
                        </span>
                      )}
                      <span className="trip-ticket__people">
                        {pluralTravelers(names.length)} · {names.join(", ")}
                      </span>
                      <span className="trip-ticket__ref">
                        Ref {trip.booking_id}
                        {total && <b>{total}</b>}
                      </span>
                    </button>

                    {!cancelled &&
                      (confirmingCancel === trip.booking_id ? (
                        <div className="trip-ticket__confirm" role="alert">
                          <p>Cancel this booking{trip.return_flight_id ? " (both flights)" : ""}? This can't be undone.</p>
                          <div>
                            <button
                              type="button"
                              className="trip-ticket__danger"
                              disabled={cancelling}
                              onClick={() => void handleCancelTrip(trip.booking_id)}
                            >
                              {cancelling ? "Cancelling…" : "Yes, cancel it"}
                            </button>
                            <button type="button" className="trip-ticket__keep" onClick={() => setConfirmingCancel(null)}>
                              Keep it
                            </button>
                          </div>
                        </div>
                      ) : (
                        <button
                          type="button"
                          className="trip-ticket__cancel"
                          onClick={() => setConfirmingCancel(trip.booking_id)}
                        >
                          Cancel booking
                        </button>
                      ))}
                  </div>
                );
              })
            ))}
        </div>
      </aside>
    </div>
  );
}
