import { useId, useState } from "react";
import {
  BrainCircuit,
  Check,
  ChevronDown,
  CircleDashed,
  Hourglass,
  ListChecks,
  ShieldCheck,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";
import type { Thinking, ThinkingStep } from "../types";
import { formatDate, pluralTravelers } from "../lib/format";

const ACTION_LABELS: Record<string, string> = {
  search_flights: "Search flights",
  validate_options: "Check the options",
  create_booking: "Create the booking",
  get_flight_status: "Check flight status",
};

const INTENT_LABELS: Record<string, string> = {
  search_flights: "Find flights",
  book_flight: "Book a flight",
  flight_status: "Flight status",
};

const ACT_LABELS: Record<string, string> = {
  select_flight: "Picked a flight",
  ask_about_flights: "Asked about the flights",
  change_mind: "Changed their mind",
  change_dates: "Changed the dates",
  change_route: "Changed the route",
  cancel: "Cancelled",
  new_search: "Started over",
  provide_passengers: "Gave traveler names",
};

const FALLBACK_LABELS: Record<string, string> = {
  understanding: "understanding your message",
  planning: "planning",
  phrasing: "wording the reply",
};

/** ["a", "b", "c"] -> "a, b and c" */
function joinWords(words: string[]): string {
  return words.length <= 1 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action.replace(/_/g, " ");
}

function SourceBadge({ source }: { source: "claude" | "rules" | null }) {
  if (!source) return null;
  return (
    <span className={`thinking-badge thinking-badge--${source}`}>
      {source === "claude" ? "Claude" : "Built-in rules"}
    </span>
  );
}

function StepIcon({ step, awaitingApproval }: { step: ThinkingStep; awaitingApproval: boolean }) {
  if (step.status === "completed") return <Check size={13} aria-hidden="true" />;
  if (step.status === "failed") return <X size={13} aria-hidden="true" />;
  if (awaitingApproval && step.action === "create_booking") return <Hourglass size={13} aria-hidden="true" />;
  return <CircleDashed size={13} aria-hidden="true" />;
}

function stepNote(step: ThinkingStep, awaitingApproval: boolean): string | null {
  if (awaitingApproval && step.action === "create_booking") return "waiting for your approval";
  if (step.status === "skipped") return "skipped";
  if (step.status === "failed") return "failed";
  if (step.status === "pending") return "next";
  return null;
}

function understoodChips(thinking: Thinking): string[] {
  const slots = thinking.understood.slots;
  const chips: string[] = [];
  if (slots.origin || slots.destination) chips.push(`${slots.origin ?? "?"} → ${slots.destination ?? "?"}`);
  if (slots.travel_date) {
    chips.push(slots.return_date ? `${formatDate(slots.travel_date)} – ${formatDate(slots.return_date)}` : formatDate(slots.travel_date));
  }
  if (slots.passengers) chips.push(pluralTravelers(slots.passengers));
  if (slots.time_of_day) chips.push(slots.time_of_day);
  if (slots.traveler_names) chips.push(`${slots.traveler_names} traveler name${slots.traveler_names === 1 ? "" : "s"}`);
  return chips;
}

export function ThinkingPanel({ thinking }: { thinking: Thinking }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const { understood, plan, tools, safety } = thinking;
  const awaiting = safety.awaiting_approval;
  const chips = understoodChips(thinking);
  const what =
    (understood.dialogue_act && ACT_LABELS[understood.dialogue_act]) ||
    (understood.intent && INTENT_LABELS[understood.intent]) ||
    null;
  const took =
    thinking.latency_ms < 1000 ? `${Math.max(1, thinking.latency_ms)} ms` : `${(thinking.latency_ms / 1000).toFixed(1)} s`;

  return (
    <div className={`thinking ${open ? "thinking--open" : ""}`}>
      <button
        type="button"
        className="thinking__toggle"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
      >
        <BrainCircuit size={13} aria-hidden="true" />
        How Pilot thought
        <span className="thinking__meta">· {took}</span>
        <ChevronDown size={13} aria-hidden="true" className="thinking__chevron" />
      </button>

      {open && (
        <div className="thinking__body" id={panelId}>
          {thinking.mode === "limited" && (
            <p className="thinking__limited">
              Claude couldn't be reached for {joinWords(thinking.fallbacks.map((f) => FALLBACK_LABELS[f] ?? f))}, so
              Pilot used its built-in rules there. Search and booking still work.
            </p>
          )}

          {(understood.source || chips.length > 0) && (
            <section className="thinking__section">
              <h4><Sparkles size={13} aria-hidden="true" /> Understood <SourceBadge source={understood.source} /></h4>
              {what && <p className="thinking__what">{what}</p>}
              {chips.length > 0 && (
                <ul className="thinking__chips">
                  {chips.map((chip) => <li key={chip}>{chip}</li>)}
                </ul>
              )}
            </section>
          )}

          {plan.steps.length > 0 && (
            <section className="thinking__section">
              <h4><ListChecks size={13} aria-hidden="true" /> Plan <SourceBadge source={plan.source} /></h4>
              <ol className="thinking__steps">
                {plan.steps.map((step) => {
                  const note = stepNote(step, awaiting);
                  return (
                    <li key={step.id} className={`thinking__step thinking__step--${awaiting && step.action === "create_booking" ? "waiting" : step.status}`}>
                      <span className="thinking__step-icon"><StepIcon step={step} awaitingApproval={awaiting} /></span>
                      <span>{actionLabel(step.action)}</span>
                      {note && <em>{note}</em>}
                    </li>
                  );
                })}
              </ol>
            </section>
          )}

          {tools.length > 0 && (
            <section className="thinking__section">
              <h4><Wrench size={13} aria-hidden="true" /> Tools called</h4>
              <ul className="thinking__tools">
                {tools.map((tool, index) => (
                  <li key={`${tool.action}-${index}`}>
                    <code>{tool.tool}.{tool.action}</code>
                    <span className={`thinking__status thinking__status--${tool.status}`}>{tool.status.replace(/_/g, " ")}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="thinking__section">
            <h4><ShieldCheck size={13} aria-hidden="true" /> Safety</h4>
            <ul className="thinking__safety">
              <li>Message checked before the agent saw it</li>
              {awaiting && <li>Nothing is booked until you approve it</li>}
              {safety.reply_redacted && <li>Sensitive details removed from the reply</li>}
            </ul>
          </section>
        </div>
      )}
    </div>
  );
}
