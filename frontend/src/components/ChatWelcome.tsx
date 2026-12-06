import { Plane } from "lucide-react";

const SUGGESTIONS = [
  {
    id: "tirana-berlin",
    label: "Tirana to Berlin for two",
    message: "I want to fly from Tirana to Berlin on October 17 for 2 passengers",
  },
  {
    id: "weekend-sep",
    label: "Plan a weekend escape",
    message: "Help me find a weekend flight from Tirana to somewhere in Europe",
  },
  {
    id: "book-now",
    label: "Book a flight now",
    message: "Book a flight now — help me choose route and date",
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
  return (
    <div className="chat-welcome chat-welcome--animated">
      <div className="chat-welcome__icon-wrap">
        <PlaneIcon />
      </div>
      <h2 className="chat-welcome__title">Where would you like to go?</h2>
      <p className="chat-welcome__subtitle">Pick a suggestion or type your own message below.</p>
      <div className="chat-suggestions" role="group" aria-label="Suggested prompts">
        {SUGGESTIONS.map((item, index) => (
          <button
            key={item.id}
            type="button"
            className="chat-suggestion-chip"
            style={{ animationDelay: `${120 + index * 80}ms` }}
            disabled={disabled}
            onClick={() => onSuggestion(item.message)}
          >
            {item.label}
          </button>
        ))}
      </div>
    </div>
  );
}
