import { Plane } from "lucide-react";
import { useI18n } from "../i18n";

const SUGGESTIONS = [
  {
    id: "tirana-berlin",
    en: { label: "Tirana to Berlin for two", message: "I want to fly from Tirana to Berlin on October 17 for 2 passengers" },
    sq: { label: "Tiranë–Berlin për dy", message: "Dua të fluturoj nga Tirana në Berlin më 17 tetor për 2 pasagjerë" },
  },
  {
    id: "weekend-sep",
    en: { label: "Plan a weekend escape", message: "Help me find a weekend flight from Tirana to somewhere in Europe" },
    sq: { label: "Planifiko një fundjavë", message: "Më ndihmo të gjej një fluturim për fundjavë nga Tirana diku në Evropë" },
  },
  {
    id: "book-now",
    en: { label: "Book a flight now", message: "Book a flight now — help me choose route and date" },
    sq: { label: "Rezervo një fluturim tani", message: "Dua të rezervoj një fluturim tani — më ndihmo të zgjedh linjën dhe datën" },
  },
] as const;

type ChatWelcomeProps = {
  onSuggestion: (message: string) => void;
  disabled?: boolean;
};

function PlaneIcon() {
  return <Plane className="chat-welcome__plane" size={52} strokeWidth={1.5} aria-hidden="true" />;
}

export function ChatWelcome({ onSuggestion, disabled = false }: ChatWelcomeProps) {
  const { lang, tr } = useI18n();
  return (
    <div className="chat-welcome chat-welcome--animated">
      <div className="chat-welcome__icon-wrap">
        <PlaneIcon />
      </div>
      <h2 className="chat-welcome__title">{tr("Where would you like to go?", "Ku do të shkosh?")}</h2>
      <p className="chat-welcome__subtitle">{tr("Pick a suggestion or type your own message below.", "Zgjidh një sugjerim ose shkruaj mesazhin tënd më poshtë.")}</p>
      <div className="chat-suggestions" role="group" aria-label={tr("Suggested prompts", "Sugjerime")}>
        {SUGGESTIONS.map((item, index) => (
          <button
            key={item.id}
            type="button"
            className="chat-suggestion-chip"
            style={{ animationDelay: `${120 + index * 80}ms` }}
            disabled={disabled}
            onClick={() => onSuggestion(item[lang].message)}
          >
            {item[lang].label}
          </button>
        ))}
      </div>
    </div>
  );
}
