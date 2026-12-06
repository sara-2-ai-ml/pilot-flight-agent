import { useEffect, useRef } from "react";
import { ArrowLeft, CalendarDays, Pencil, Plane, Users } from "lucide-react";
import { PilotLogo } from "./PilotLogo";
import type { ChatMessage, FlightOptions, PendingApproval } from "../types";
import { ChatInput, type ChatInputHandle } from "./ChatInput";
import { ChatWelcome } from "./ChatWelcome";
import { FlightResults } from "./FlightResults";
import { RichText } from "./RichText";
import { TripChip } from "./TripChip";
import { formatDate, formatTime, humanizeAgentText, pluralTravelers } from "../lib/format";

type ChatPanelProps = {
  messages: ChatMessage[];
  loading: boolean;
  error: string | null;
  pendingApproval: PendingApproval | null;
  onClose: () => void;
  onSend: (message: string) => void;
  onChooseSeat: () => void;
  onConfirm: () => void;
  onCancelApproval: () => void;
  selectedSeat: string | null;
  showSeatAction: boolean;
};

export function ChatPanel({
  messages,
  loading,
  error,
  pendingApproval,
  onClose,
  onSend,
  onChooseSeat,
  onConfirm,
  onCancelApproval,
  selectedSeat,
  showSeatAction,
}: ChatPanelProps) {
  const threadRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<ChatInputHandle>(null);

  const handleSuggestion = (message: string) => {
    inputRef.current?.fillAndSend(message);
  };

  const activeTrip: FlightOptions | undefined = [...messages].reverse().find((m) => m.flights)?.flights;
  const lastMessage = messages[messages.length - 1];
  const showQuickReplies = !loading && !pendingApproval && lastMessage?.role === "agent" && !!lastMessage.flights;

  useEffect(() => {
    const node = threadRef.current;
    if (node) {
      node.scrollTop = node.scrollHeight;
    }
  }, [messages, loading, pendingApproval]);

  return (
    <div className="chat-screen">
      <div className="chat-screen__backdrop" aria-hidden="true" />

      <div className="chat-screen__frame chat-screen__frame--enter">
        <header className="chat-screen__header">
          <button type="button" className="chat-back-btn" onClick={onClose} aria-label="Back">
            <ArrowLeft size={20} />
          </button>
          <div className="chat-screen__brand">
            <PilotLogo size={34} idSuffix="chat" />
            <span>
              <span className="chat-brand-mark">Pilot</span>
              <span className="chat-brand-sub"><i aria-hidden="true" /> Your AI travel companion</span>
            </span>
          </div>
          <div className="chat-header-spacer" />
        </header>

        {activeTrip && (
          <div className="trip-bar">
            <span className="trip-bar__route">
              {activeTrip.origin} <Plane size={13} aria-hidden="true" /> {activeTrip.destination}
            </span>
            <span><CalendarDays size={13} aria-hidden="true" /> {formatDate(activeTrip.date)}{activeTrip.return_date ? ` – ${formatDate(activeTrip.return_date)}` : ""}</span>
            <span><Users size={13} aria-hidden="true" /> {pluralTravelers(activeTrip.passengers)}</span>
            <button type="button" className="trip-bar__edit" onClick={onClose}>
              <Pencil size={12} aria-hidden="true" /> Edit
            </button>
          </div>
        )}

        <main className="chat-screen__main">
          {error && <div className="banner banner--error chat-banner">{error}</div>}

          <div className="chat-thread" ref={threadRef}>
            {messages.length === 0 && !loading && (
              <ChatWelcome onSuggestion={handleSuggestion} disabled={loading} />
            )}
            {messages.map((message) => {
              if (message.role === "user" && message.summary) {
                return (
                  <div key={message.id} className="bubble bubble--user bubble--trip" title={message.text}>
                    <TripChip summary={message.summary} />
                  </div>
                );
              }
              if (message.role !== "user" && message.flights) {
                return (
                  <div key={message.id} className="agent-row">
                    <span className="agent-avatar" aria-hidden="true"><PilotLogo size={30} idSuffix={message.id} /></span>
                    <div className="bubble bubble--agent bubble--flights">
                      <FlightResults
                        options={message.flights}
                        disabled={loading || !!pendingApproval}
                        onSelect={(flightId) => onSend(`Book ${flightId}`)}
                      />
                    </div>
                  </div>
                );
              }
              if (message.role === "user") {
                return (
                  <div key={message.id} className="bubble bubble--user">
                    {message.text}
                  </div>
                );
              }
              return (
                <div key={message.id} className="agent-row">
                  <span className="agent-avatar" aria-hidden="true"><PilotLogo size={30} idSuffix={message.id} /></span>
                  <div className={`bubble bubble--${message.role}`}>
                    <RichText text={humanizeAgentText(message.text)} />
                  </div>
                </div>
              );
            })}
            {showQuickReplies && (
              <div className="quick-replies" role="group" aria-label="Quick replies">
                <button type="button" onClick={() => onSend("Book the first one")}>Book the first one</button>
                <button type="button" onClick={onClose}>Change dates</button>
                <button type="button" onClick={onClose}>New search</button>
              </div>
            )}
            {loading && (
              <div className="agent-row" role="status" aria-label="Pilot is typing">
                <span className="agent-avatar" aria-hidden="true"><PilotLogo size={30} idSuffix="typing" /></span>
                <div className="bubble bubble--agent typing-dots">
                  <i /><i /><i />
                  <span>Pilot is looking…</span>
                </div>
              </div>
            )}
          </div>
        </main>

        <footer className="chat-screen__footer">
          {pendingApproval && (
            <div className="approval-card approval-card--large">
              <div className="approval-card__head">
                <p className="approval-title">Ready to book</p>
                <p className="approval-route">
                  {pendingApproval.route.origin_city ?? pendingApproval.route.origin} (
                  {pendingApproval.route.origin}) →{" "}
                  {pendingApproval.route.destination_city ?? pendingApproval.route.destination} (
                  {pendingApproval.route.destination})
                </p>
              </div>
              <dl className="approval-details">
                <div>
                  <dt>Date</dt>
                  <dd>{formatDate(pendingApproval.route.date)}</dd>
                </div>
                <div>
                  <dt>Flight</dt>
                  <dd>{pendingApproval.flight.id}</dd>
                </div>
                <div>
                  <dt>Time</dt>
                  <dd>{formatTime(pendingApproval.flight.departure_time)} → {formatTime(pendingApproval.flight.arrival_time)}</dd>
                </div>
                <div>
                  <dt>Passenger</dt>
                  <dd>{pendingApproval.passenger}</dd>
                </div>
                {selectedSeat && (
                  <div>
                    <dt>Seat</dt>
                    <dd>{selectedSeat}</dd>
                  </div>
                )}
              </dl>
              <div className="approval-actions approval-actions--large">
                <button type="button" className="pill-btn pill-btn--accent" onClick={onConfirm}>
                  Pay & book
                </button>
                <button type="button" className="pill-btn pill-btn--ghost" onClick={onChooseSeat}>
                  Choose seat
                </button>
                <button type="button" className="pill-btn pill-btn--ghost" onClick={onCancelApproval}>
                  Cancel
                </button>
              </div>
            </div>
          )}

          {showSeatAction && !pendingApproval && !loading && (
            <div className="chat-actions">
              <button type="button" className="pill-btn pill-btn--accent" onClick={onChooseSeat}>
                Choose seat
              </button>
            </div>
          )}

          <ChatInput ref={inputRef} disabled={loading} onSend={onSend} />
        </footer>
      </div>
    </div>
  );
}
