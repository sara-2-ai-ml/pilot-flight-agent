import { useEffect, useRef, useState } from "react";
import { ArrowLeft, CalendarDays, History, Pencil, Plane, Users } from "lucide-react";
import { PilotLogo } from "./PilotLogo";
import type { AgentStage } from "../api/client";
import type { ChatMessage, FlightOptions, PendingApproval } from "../types";
import { ApprovalCard } from "./ApprovalCard";
import { ChatInput, type ChatInputHandle } from "./ChatInput";
import { ChatWelcome } from "./ChatWelcome";
import { FlightResults } from "./FlightResults";
import { RichText } from "./RichText";
import { ThinkingPanel } from "./ThinkingPanel";
import { TripChip } from "./TripChip";
import { formatDate, humanizeAgentText, pluralTravelers } from "../lib/format";
import { useI18n } from "../i18n";
import { LanguageSwitch } from "./LanguageSwitch";

type ChatPanelProps = {
  messages: ChatMessage[];
  loading: boolean;
  error: string | null;
  pendingApproval: PendingApproval | null;
  onClose: () => void;
  /** `generated`: written by the website (button), so Pilot answers in the site language. */
  onSend: (message: string, options?: { generated?: boolean; display?: string }) => void;
  onChooseSeat: () => void;
  onConfirm: (passengers: string[]) => void;
  onCancelApproval: () => void;
  selectedSeat: string | null;
  showSeatAction: boolean;
  onOpenHistory?: () => void;
  limited?: boolean;
  /** Limited because the demo's Claude budget for today is used up (not an outage). */
  dailyBudgetUsed?: boolean;
  /** What Pilot is doing right now, while a reply is on its way. */
  stage?: AgentStage | null;
};

const STAGE_LABELS: Record<AgentStage, [string, string]> = {
  received: ["Pilot is thinking…", "Pilot po mendon…"],
  understanding: ["Understanding your message…", "Po kuptoj mesazhin…"],
  planning: ["Planning the next steps…", "Po planifikoj hapat…"],
  searching: ["Searching flights…", "Po kërkoj fluturime…"],
  phrasing: ["Writing the reply…", "Po shkruaj përgjigjen…"],
};

/** Seconds since the reply was requested — waiting feels shorter when it's visible. */
function TypingTimer() {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const started = performance.now();
    const id = window.setInterval(() => setElapsed((performance.now() - started) / 1000), 100);
    return () => window.clearInterval(id);
  }, []);
  return elapsed >= 1 ? <small className="typing-dots__timer">{elapsed.toFixed(1)} s</small> : null;
}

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
  onOpenHistory,
  limited = false,
  dailyBudgetUsed = false,
  stage = null,
}: ChatPanelProps) {
  const { tr } = useI18n();
  const threadRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<ChatInputHandle>(null);

  const handleSuggestion = (message: string) => {
    inputRef.current?.fillAndSend(message);
  };

  // The trip bar follows the conversation: it disappears once the server says the listed
  // trip is over (a new trip started, or nothing is listed any more).
  const lastTripMessage = [...messages].reverse().find((m) => m.flights || m.tripClosed);
  const activeTrip: FlightOptions | undefined = lastTripMessage?.tripClosed ? undefined : lastTripMessage?.flights;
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
          <button type="button" className="chat-back-btn" onClick={onClose} aria-label={tr("Back", "Kthehu")}>
            <ArrowLeft size={20} />
          </button>
          <div className="chat-screen__brand">
            <PilotLogo size={34} idSuffix="chat" />
            <span>
              <span className="chat-brand-mark">Pilot</span>
              {limited ? (
                <span
                  className="chat-brand-sub chat-brand-sub--limited"
                  role="status"
                  title={
                    dailyBudgetUsed
                      ? tr(
                          "Today's Claude budget for this demo is used up, so Pilot is using its built-in rules until tomorrow. Search and booking still work.",
                          "Buxheti i sotëm i Claude për këtë demo u mbarua, ndaj Pilot po përdor rregullat e veta deri nesër. Kërkimi dhe rezervimi funksionojnë.",
                        )
                      : tr(
                          "Claude couldn't be reached, so Pilot is using its built-in rules. Search and booking still work; replies may sound simpler.",
                          "Claude nuk u arrit, ndaj Pilot po përdor rregullat e veta. Kërkimi dhe rezervimi funksionojnë; përgjigjet mund të duken më të thjeshta.",
                        )
                  }
                >
                  <i aria-hidden="true" /> {tr("Limited mode · built-in rules", "Modalitet i kufizuar · rregulla të brendshme")}
                </span>
              ) : (
                <span className="chat-brand-sub"><i aria-hidden="true" /> {tr("Your AI travel companion", "Shoqëruesi yt i udhëtimit")}</span>
              )}
            </span>
          </div>
          <div className="chat-header-actions">
            <LanguageSwitch compact />
            {onOpenHistory && (
              <button type="button" className="chat-back-btn chat-history-btn" onClick={onOpenHistory} aria-label={tr("History", "Historiku")} title={tr("History", "Historiku")}>
                <History size={19} />
              </button>
            )}
          </div>
        </header>

        {activeTrip && (
          <div className="trip-bar">
            <span className="trip-bar__route">
              {activeTrip.origin} <Plane size={13} aria-hidden="true" /> {activeTrip.destination}
            </span>
            <span><CalendarDays size={13} aria-hidden="true" /> {formatDate(activeTrip.date)}{activeTrip.return_date ? ` – ${formatDate(activeTrip.return_date)}` : ""}</span>
            <span><Users size={13} aria-hidden="true" /> {pluralTravelers(activeTrip.passengers)}</span>
            <button type="button" className="trip-bar__edit" onClick={onClose}>
              <Pencil size={12} aria-hidden="true" /> {tr("Edit", "Ndrysho")}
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
                    <div className="agent-stack agent-stack--wide">
                      <div className="bubble bubble--agent bubble--flights">
                        <FlightResults
                          options={message.flights}
                          disabled={loading || !!pendingApproval}
                          onSelect={(flightId) => onSend(`Book ${flightId}`, { generated: true, display: tr(`Book ${flightId}`, `Rezervo ${flightId}`) })}
                        />
                      </div>
                      {message.thinking && <ThinkingPanel thinking={message.thinking} />}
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
                  <div className="agent-stack">
                    <div className={`bubble bubble--${message.role}`}>
                      <RichText text={humanizeAgentText(message.text)} />
                    </div>
                    {message.thinking && <ThinkingPanel thinking={message.thinking} />}
                  </div>
                </div>
              );
            })}
            {showQuickReplies && (
              <div className="quick-replies" role="group" aria-label={tr("Quick replies", "Përgjigje të shpejta")}>
                <button
                  type="button"
                  onClick={() => onSend("Book the first one", { generated: true, display: tr("Book the first one", "Rezervo të parin") })}
                >
                  {tr("Book the first one", "Rezervo të parin")}
                </button>
                <button type="button" onClick={onClose}>{tr("Change dates", "Ndrysho datat")}</button>
                <button type="button" onClick={onClose}>{tr("New search", "Kërkim i ri")}</button>
              </div>
            )}
            {loading && (
              <div className="agent-row" role="status" aria-label={tr("Pilot is typing", "Pilot po shkruan")}>
                <span className="agent-avatar" aria-hidden="true"><PilotLogo size={30} idSuffix="typing" /></span>
                <div className="bubble bubble--agent typing-dots">
                  <i /><i /><i />
                  <span key={stage ?? "waiting"} className="typing-dots__stage">{tr(...STAGE_LABELS[stage ?? "received"])}</span>
                  <TypingTimer />
                </div>
              </div>
            )}
          </div>
        </main>

        <footer className="chat-screen__footer">
          {pendingApproval && (
            <ApprovalCard
              approval={pendingApproval}
              selectedSeat={selectedSeat}
              onConfirm={onConfirm}
              onChooseSeat={onChooseSeat}
              onCancel={onCancelApproval}
            />
          )}

          {showSeatAction && !pendingApproval && !loading && (
            <div className="chat-actions">
              <button type="button" className="pill-btn pill-btn--accent" onClick={onChooseSeat}>
                {tr("Choose seat", "Zgjidh vendin")}
              </button>
            </div>
          )}

          <ChatInput
            ref={inputRef}
            disabled={loading}
            placeholder={tr("Message PILOT… e.g. Book the first flight", "Shkruaj PILOT-it… p.sh. Rezervo fluturimin e parë")}
            onSend={(text) => onSend(text)}
          />
        </footer>
      </div>
    </div>
  );
}
