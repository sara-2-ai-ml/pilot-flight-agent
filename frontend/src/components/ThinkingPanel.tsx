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
  Timer,
  Wrench,
  X,
} from "lucide-react";
import type { Thinking, ThinkingStep } from "../types";
import { formatDate, pluralTravelers } from "../lib/format";
import { locale, tr } from "../i18n";

type Label = [en: string, sq: string];

const ACTION_LABELS: Record<string, Label> = {
  search_flights: ["Search flights", "Kërko fluturime"],
  validate_options: ["Check the options", "Kontrollo opsionet"],
  create_booking: ["Create the booking", "Krijo rezervimin"],
  get_flight_status: ["Check flight status", "Kontrollo statusin e fluturimit"],
};

const INTENT_LABELS: Record<string, Label> = {
  search_flights: ["Find flights", "Gjej fluturime"],
  book_flight: ["Book a flight", "Rezervo një fluturim"],
  flight_status: ["Flight status", "Statusi i fluturimit"],
};

const ACT_LABELS: Record<string, Label> = {
  select_flight: ["Picked a flight", "Zgjodhi një fluturim"],
  ask_about_flights: ["Asked about the flights", "Pyeti për fluturimet"],
  change_mind: ["Changed their mind", "Ndryshoi mendje"],
  change_dates: ["Changed the dates", "Ndryshoi datat"],
  change_route: ["Changed the route", "Ndryshoi linjën"],
  cancel: ["Cancelled", "Anuloi"],
  new_search: ["Started over", "Filloi nga e para"],
  provide_passengers: ["Gave traveler names", "Dha emrat e udhëtarëve"],
};

const FALLBACK_LABELS: Record<string, Label> = {
  understanding: ["understanding your message", "kuptimin e mesazhit"],
  planning: ["planning", "planifikimin"],
  phrasing: ["wording the reply", "formulimin e përgjigjes"],
};

const STEP_LABELS: Record<string, Label> = {
  understanding: ["Understanding", "Kuptimi"],
  planning: ["Planning", "Planifikimi"],
  phrasing: ["Wording the reply", "Formulimi i përgjigjes"],
};

const TOOL_STATUS_LABELS: Record<string, Label> = {
  completed: ["completed", "përfunduar"],
  pending_approval: ["pending approval", "pret miratimin"],
  failed: ["failed", "dështoi"],
  skipped: ["skipped", "anashkaluar"],
};

function label(map: Record<string, Label>, key: string): string | undefined {
  const entry = map[key];
  return entry ? tr(...entry) : undefined;
}

/** "claude-haiku-5-5" → "Haiku 5.5" */
function modelLabel(model: string): string {
  const match = /claude-(\w+)-(\d+)-(\d+)/.exec(model);
  if (!match) return model;
  return `${match[1][0].toUpperCase()}${match[1].slice(1)} ${match[2]}.${match[3]}`;
}

function formatUsd(value: number | null): string {
  if (value == null) return "—";
  if (value === 0) return "$0";
  if (value < 0.01) return `$${value.toFixed(4)}`;
  return `$${value.toFixed(3)}`;
}

function formatMs(ms: number): string {
  return ms < 1000 ? `${Math.max(1, ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** ["a", "b", "c"] -> "a, b and c" */
function joinWords(words: string[]): string {
  const and = tr("and", "dhe");
  return words.length <= 1 ? words.join("") : `${words.slice(0, -1).join(", ")} ${and} ${words[words.length - 1]}`;
}

function actionLabel(action: string): string {
  return label(ACTION_LABELS, action) ?? action.replace(/_/g, " ");
}

function SourceBadge({ source }: { source: "claude" | "rules" | null }) {
  if (!source) return null;
  return (
    <span className={`thinking-badge thinking-badge--${source}`}>
      {source === "claude" ? "Claude" : tr("Built-in rules", "Rregulla të brendshme")}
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
  if (awaitingApproval && step.action === "create_booking") return tr("waiting for your approval", "pret miratimin tënd");
  if (step.status === "skipped") return tr("skipped", "u anashkalua");
  if (step.status === "failed") return tr("failed", "dështoi");
  if (step.status === "pending") return tr("next", "në vijim");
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
  if (slots.traveler_names) {
    chips.push(
      tr(
        `${slots.traveler_names} traveler name${slots.traveler_names === 1 ? "" : "s"}`,
        `${slots.traveler_names} ${slots.traveler_names === 1 ? "emër udhëtari" : "emra udhëtarësh"}`,
      ),
    );
  }
  return chips;
}

export function ThinkingPanel({ thinking }: { thinking: Thinking }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const { understood, plan, tools, safety } = thinking;
  const awaiting = safety.awaiting_approval;
  const chips = understoodChips(thinking);
  const what =
    (understood.dialogue_act && label(ACT_LABELS, understood.dialogue_act)) ||
    (understood.intent && label(INTENT_LABELS, understood.intent)) ||
    null;
  const took = formatMs(thinking.latency_ms);
  const calls = thinking.calls ?? [];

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
        {tr("How Pilot thought", "Si mendoi Pilot")}
        <span className="thinking__meta">
          · {took}
          {thinking.cost_usd ? ` · ${formatUsd(thinking.cost_usd)}` : ""}
        </span>
        <ChevronDown size={13} aria-hidden="true" className="thinking__chevron" />
      </button>

      {open && (
        <div className="thinking__body" id={panelId}>
          {thinking.mode === "limited" && thinking.limited_reason === "daily_budget" && (
            <p className="thinking__limited">
              {tr(
                "Today's Claude budget for this demo is used up, so Pilot answered with its built-in rules. Search and booking still work; Claude is back tomorrow.",
                "Buxheti i sotëm i Claude për këtë demo u mbarua, ndaj Pilot u përgjigj me rregullat e veta. Kërkimi dhe rezervimi funksionojnë; Claude kthehet nesër.",
              )}
            </p>
          )}
          {thinking.mode === "limited" && thinking.limited_reason !== "daily_budget" && (
            <p className="thinking__limited">
              {tr(
                `Claude couldn't be reached for ${joinWords(thinking.fallbacks.map((f) => label(FALLBACK_LABELS, f) ?? f))}, so Pilot used its built-in rules there. Search and booking still work.`,
                `Claude nuk u arrit për ${joinWords(thinking.fallbacks.map((f) => label(FALLBACK_LABELS, f) ?? f))}, ndaj Pilot përdori rregullat e veta. Kërkimi dhe rezervimi funksionojnë.`,
              )}
            </p>
          )}

          {(understood.source || chips.length > 0) && (
            <section className="thinking__section">
              <h4><Sparkles size={13} aria-hidden="true" /> {tr("Understood", "Kuptoi")} <SourceBadge source={understood.source} /></h4>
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
              <h4><ListChecks size={13} aria-hidden="true" /> {tr("Plan", "Plani")} <SourceBadge source={plan.source} /></h4>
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
              <h4><Wrench size={13} aria-hidden="true" /> {tr("Tools called", "Mjetet e thirrura")}</h4>
              <ul className="thinking__tools">
                {tools.map((tool, index) => (
                  <li key={`${tool.action}-${index}`}>
                    <code>{tool.tool}.{tool.action}</code>
                    <span className={`thinking__status thinking__status--${tool.status}`}>{label(TOOL_STATUS_LABELS, tool.status) ?? tool.status.replace(/_/g, " ")}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {calls.length > 0 && (
            <section className="thinking__section">
              <h4><Timer size={13} aria-hidden="true" /> {tr("Time & cost", "Koha & kostoja")}</h4>
              <ul className="thinking__timings">
                {calls.map((call, index) => (
                  <li key={`${call.step}-${index}`}>
                    <span>
                      {label(STEP_LABELS, call.step) ?? call.step}
                      {call.model && <em className="thinking__model"> · {modelLabel(call.model)}</em>}
                    </span>
                    <span
                      title={tr(
                        `${call.input_tokens.toLocaleString(locale())} tokens in (${call.cached_tokens.toLocaleString(locale())} from cache) · ${call.output_tokens.toLocaleString(locale())} out`,
                        `${call.input_tokens.toLocaleString(locale())} tokena hyrje (${call.cached_tokens.toLocaleString(locale())} nga cache) · ${call.output_tokens.toLocaleString(locale())} dalje`,
                      )}
                    >
                      {formatMs(call.ms)} · {formatUsd(call.cost_usd)}
                    </span>
                  </li>
                ))}
                <li className="thinking__timings-total">
                  <span>{tr("This reply", "Kjo përgjigje")}</span>
                  <span>{formatMs(thinking.latency_ms)} · {formatUsd(thinking.cost_usd ?? null)}</span>
                </li>
                {thinking.conversation_cost_usd != null && (
                  <li className="thinking__timings-conversation">
                    <span>{tr("Whole conversation so far", "Gjithë biseda deri tani")}</span>
                    <span>{formatUsd(thinking.conversation_cost_usd)}</span>
                  </li>
                )}
              </ul>
              <p className="thinking__fineprint">{tr("Estimated from token usage and Anthropic's published prices.", "Vlerësuar nga tokenat e përdorur dhe çmimet e publikuara të Anthropic.")}</p>
            </section>
          )}

          <section className="thinking__section">
            <h4><ShieldCheck size={13} aria-hidden="true" /> {tr("Safety", "Siguria")}</h4>
            <ul className="thinking__safety">
              <li>{tr("Message checked before the agent saw it", "Mesazhi u kontrollua para se ta shihte agjenti")}</li>
              {awaiting && <li>{tr("Nothing is booked until you approve it", "Asgjë nuk rezervohet pa miratimin tënd")}</li>}
              {safety.reply_redacted && <li>{tr("Sensitive details removed from the reply", "Të dhënat e ndjeshme u hoqën nga përgjigjja")}</li>}
            </ul>
          </section>
        </div>
      )}
    </div>
  );
}
