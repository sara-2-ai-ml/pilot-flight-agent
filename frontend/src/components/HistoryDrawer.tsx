import { useEffect, useState } from "react";
import { Brain, MessageSquare, Plane, Plus, Ticket, Trash2, X } from "lucide-react";
import {
  cancelTrip,
  deleteConversation,
  forgetPreferences,
  getPreferences,
  listConversations,
  listTrips,
  type UserPreferences,
} from "../api/client";
import { albanianDate, formatDate, formatMoney, formatShortDate, formatTime, pluralTravelers } from "../lib/format";
import type { ConversationListItem, ConversationStatus, TripListItem } from "../types";
import { getLang, tr } from "../i18n";

type Tab = "conversations" | "trips";

type HistoryDrawerProps = {
  open: boolean;
  activeConversationId: string | null;
  onClose: () => void;
  onOpenConversation: (conversationId: string) => void;
  onNewTrip: () => void;
  onDeleted: (conversationId: string) => void;
};

const STATUS_LABEL: Record<ConversationStatus, [string, string]> = {
  booked: ["Booked", "Rezervuar"],
  awaiting_approval: ["Waiting for you", "Të pret ty"],
  flights_found: ["Flights found", "U gjetën fluturime"],
  planning: ["Planning", "Në planifikim"],
};

function relativeTime(iso: string): string {
  const then = new Date(iso.includes("T") ? iso : iso.replace(" ", "T") + "Z").getTime();
  if (Number.isNaN(then)) return "";
  const minutes = Math.round((Date.now() - then) / 60000);
  if (minutes < 1) return tr("just now", "tani");
  if (minutes < 60) return tr(`${minutes} min ago`, `${minutes} min më parë`);
  const hours = Math.round(minutes / 60);
  if (hours < 24) return tr(`${hours} h ago`, `${hours} orë më parë`);
  const days = Math.round(hours / 24);
  if (days < 7) return days === 1 ? tr("yesterday", "dje") : tr(`${days} days ago`, `${days} ditë më parë`);
  return getLang() === "sq"
    ? albanianDate(new Date(then))
    : new Date(then).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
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
  const [preferences, setPreferences] = useState<UserPreferences | null>(null);
  const [forgetting, setForgetting] = useState(false);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setError(null);
    getPreferences()
      .then((prefs) => {
        if (!cancelled) setPreferences(prefs);
      })
      .catch(() => {
        if (!cancelled) setPreferences(null); // a nicety: the drawer works without it
      });
    Promise.all([listConversations(), listTrips()])
      .then(([conversationList, tripList]) => {
        if (cancelled) return;
        setConversations(conversationList);
        setTrips(tripList);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : tr("Could not load your history.", "Historiku nuk u ngarkua dot."));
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
      setError(err instanceof Error ? err.message : tr("Could not delete that conversation.", "Biseda nuk u fshi dot."));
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
      setError(err instanceof Error ? err.message : tr("Could not cancel that booking.", "Rezervimi nuk u anulua dot."));
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="history-layer" role="dialog" aria-modal="true" aria-label={tr("Your trips and conversations", "Udhëtimet dhe bisedat e tua")}>
      <button type="button" className="history-backdrop" aria-label={tr("Close history", "Mbyll historikun")} onClick={onClose} />
      <aside className="history-drawer">
        <header className="history-drawer__header">
          <div>
            <p className="history-drawer__eyebrow">{tr("Your travel log", "Ditari yt i udhëtimeve")}</p>
            <h2>{tr("History", "Historiku")}</h2>
          </div>
          <button type="button" className="history-icon-btn" onClick={onClose} aria-label={tr("Close", "Mbyll")}>
            <X size={18} />
          </button>
        </header>

        <button type="button" className="history-new" onClick={onNewTrip}>
          <Plus size={16} aria-hidden="true" /> {tr("Plan a new trip", "Planifiko një udhëtim të ri")}
        </button>

        {preferences?.home_airport && (
          <div className="history-memory">
            <Brain size={15} aria-hidden="true" />
            <p>
              {tr("Pilot remembers you usually fly from", "Pilot mban mend që zakonisht niseni nga")}{" "}
              <strong>{preferences.home_airport_city ?? preferences.home_airport}</strong>{" "}
              {tr("and will offer it first.", "dhe do ta propozojë të parin.")}
            </p>
            <button
              type="button"
              className="history-memory__forget"
              disabled={forgetting}
              onClick={() => {
                setForgetting(true);
                forgetPreferences()
                  .then(() => setPreferences({ home_airport: null, home_airport_city: null, searches: 0 }))
                  .catch((err) => setError(err instanceof Error ? err.message : tr("Could not forget that.", "Nuk u harrua dot.")))
                  .finally(() => setForgetting(false));
              }}
            >
              {forgetting ? tr("Forgetting…", "Po e harroj…") : tr("Forget", "Harroje")}
            </button>
          </div>
        )}

        <div className="history-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "conversations"}
            className={tab === "conversations" ? "is-active" : ""}
            onClick={() => setTab("conversations")}
          >
            <MessageSquare size={14} aria-hidden="true" /> {tr("Conversations", "Bisedat")}
            {conversations && <span className="history-count">{conversations.length}</span>}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "trips"}
            className={tab === "trips" ? "is-active" : ""}
            onClick={() => setTab("trips")}
          >
            <Ticket size={14} aria-hidden="true" /> {tr("My trips", "Udhëtimet e mia")}
            {trips && <span className="history-count">{trips.length}</span>}
          </button>
        </div>

        {error && <p className="history-error">{error}</p>}

        <div className="history-list">
          {tab === "conversations" &&
            (conversations === null ? (
              <p className="history-empty">{tr("Loading…", "Po ngarkohet…")}</p>
            ) : conversations.length === 0 ? (
              <p className="history-empty">{tr("No conversations yet. Tell Pilot where you'd like to go.", "Ende s’ka biseda. Thuaji Pilot-it ku do të shkosh.")}</p>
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
                        {tr(...STATUS_LABEL[item.status])}
                      </span>
                      {item.subtitle && <span>{formatDate(item.subtitle.slice(0, 10))}</span>}
                      <span>{relativeTime(item.updated_at)}</span>
                    </span>
                  </button>
                  <button
                    type="button"
                    className="history-icon-btn history-item__delete"
                    onClick={() => handleDelete(item.conversation_id)}
                    aria-label={`${tr("Delete", "Fshi")} ${item.title}`}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              ))
            ))}

          {tab === "trips" &&
            (trips === null ? (
              <p className="history-empty">{tr("Loading…", "Po ngarkohet…")}</p>
            ) : upcoming.length === 0 ? (
              <p className="history-empty">{tr("No bookings yet. Once you confirm a flight, it shows up here.", "Ende s’ka rezervime. Pasi të konfirmosh një fluturim, shfaqet këtu.")}</p>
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
                      aria-label={tr(`Open the conversation for ${trip.origin} to ${trip.destination}`, `Hap bisedën për ${trip.origin} – ${trip.destination}`)}
                    >
                      <span className="trip-ticket__route">
                        <strong>{trip.origin}</strong>
                        <Plane size={14} aria-hidden="true" />
                        <strong>{trip.destination}</strong>
                        {trip.return_flight_id && <small className="trip-ticket__rt">{tr("return", "me kthim")}</small>}
                        {cancelled && <small className="trip-ticket__status">{tr("Cancelled", "Anuluar")}</small>}
                      </span>
                      <span className="trip-ticket__cities">
                        {(trip.origin_city ?? trip.origin) + " → " + (trip.destination_city ?? trip.destination)}
                      </span>
                      <span className="trip-ticket__row">
                        <span>{tr("Out", "Vajtja")} · {dateOf(trip.departure_time)}</span>
                        <span>
                          {formatTime(trip.departure_time)} → {formatTime(trip.arrival_time)}
                        </span>
                        <span>{trip.flight_id}</span>
                      </span>
                      {trip.return_flight_id && trip.return_departure_time && (
                        <span className="trip-ticket__row trip-ticket__row--back">
                          <span>{tr("Back", "Kthimi")} · {dateOf(trip.return_departure_time)}</span>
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
                        {tr("Ref", "Ref.")} {trip.booking_id}
                        {total && <b>{total}</b>}
                      </span>
                    </button>

                    {!cancelled &&
                      (confirmingCancel === trip.booking_id ? (
                        <div className="trip-ticket__confirm" role="alert">
                          <p>
                            {trip.return_flight_id
                              ? tr("Cancel this booking (both flights)? This can't be undone.", "Ta anuloj këtë rezervim (të dy fluturimet)? Kjo s’kthehet më.")
                              : tr("Cancel this booking? This can't be undone.", "Ta anuloj këtë rezervim? Kjo s’kthehet më.")}
                          </p>
                          <div>
                            <button
                              type="button"
                              className="trip-ticket__danger"
                              disabled={cancelling}
                              onClick={() => void handleCancelTrip(trip.booking_id)}
                            >
                              {cancelling ? tr("Cancelling…", "Po anuloj…") : tr("Yes, cancel it", "Po, anuloje")}
                            </button>
                            <button type="button" className="trip-ticket__keep" onClick={() => setConfirmingCancel(null)}>
                              {tr("Keep it", "Mbaje")}
                            </button>
                          </div>
                        </div>
                      ) : (
                        <button
                          type="button"
                          className="trip-ticket__cancel"
                          onClick={() => setConfirmingCancel(trip.booking_id)}
                        >
                          {tr("Cancel booking", "Anulo rezervimin")}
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
