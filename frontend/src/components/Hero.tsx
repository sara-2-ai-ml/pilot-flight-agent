import { useI18n } from "../i18n";
import { TicketScene } from "./TicketScene";
import { ArrowRight, Briefcase, Check, Gift, Languages, Lock, Plane, Sun } from "lucide-react";

type HeroProps = { onOpenChat: () => void };

const IDEAS = [
  { icon: Gift, en: "Home to Tirana for Christmas", sq: "Në shtëpi në Tiranë për Krishtlindje" },
  { icon: Sun, en: "A long weekend in Rome", sq: "Një fundjavë e gjatë në Romë" },
  { icon: Briefcase, en: "Frankfurt for a Monday meeting", sq: "Frankfurt për një takim të hënën" },
];

const PROMISES = [
  { icon: Check, en: "You approve every booking", sq: "Ti miraton çdo rezervim" },
  { icon: Languages, en: "Speaks English & Shqip", sq: "Flet shqip dhe anglisht" },
  { icon: Lock, en: "Personal data kept out of logs", sq: "Të dhënat personale nuk ruhen në log" },
];

export function Hero({ onOpenChat }: HeroProps) {
  const { tr } = useI18n();
  return (
    <section className="hero hero--human">
      <svg className="flight-arc" viewBox="0 0 1200 400" preserveAspectRatio="none" aria-hidden="true">
        <path d="M-20 360 C 300 60, 800 40, 1220 220" />
      </svg>

      <div className="hero-grid">
        <div className="hero-left">
          <p className="hero-hello">{tr("Hi, I’m Pilot — your travel companion.", "Përshëndetje, jam Pilot — shoqëruesi yt i udhëtimit.")}</p>
          <h1 className="hero-headline">
            {tr("Where to", "Ku do")} <em>{tr("next?", "shkosh?")}</em>
          </h1>
          <p className="hero-copy hero-copy--human">
            {tr(
              "Tell me about your trip the way you’d tell a friend. I’ll find the flights, double-check the details, and only book when you say yes.",
              "Më trego për udhëtimin siç do t’i tregoje një shoku. Gjej fluturimet, kontrolloj detajet dhe rezervoj vetëm kur thua po.",
            )}
          </p>

          <div className="hero-actions">
            <button type="button" className="pill-btn hero-cta" onClick={onOpenChat}>
              {tr("Plan my trip", "Planifiko udhëtimin")}
              <ArrowRight size={18} />
            </button>
          </div>

          <div className="idea-row">
            <span>{tr("Try:", "Provo:")}</span>
            {IDEAS.map(({ icon: Icon, en, sq }) => (
              <button key={en} type="button" className="idea-chip" onClick={onOpenChat}>
                <Icon size={14} aria-hidden="true" />
                {tr(en, sq)}
              </button>
            ))}
          </div>
        </div>

        <div className="hero-right" id="how-it-works">
          <div className="chat-preview" role="img" aria-label={tr("Example conversation: Pilot finds a morning flight from Tirana to Frankfurt and waits for your yes before booking", "Shembull bisede: Pilot gjen një fluturim mëngjesi nga Tirana në Frankfurt dhe pret miratimin tënd para se të rezervojë")}>
            <div className="chat-preview__msg chat-preview__msg--me" aria-hidden="true">
              {tr("Can you get me to Frankfurt on the 20th? Early is fine ☕", "Më çon dot në Frankfurt më 20? Herët s’ka problem ☕")}
            </div>

            <div className="chat-preview__row" aria-hidden="true">
              <span className="chat-preview__avatar"><Plane size={15} /></span>
              <div className="chat-preview__msg chat-preview__msg--pilot">
                {tr("Found 3 flights. The", "Gjeta 3 fluturime. Ai i")} <strong>06:30</strong>{" "}
                {tr(
                  "lands at 08:45 — just in time for breakfast in Frankfurt. Shall I hold it for you?",
                  "zbret në 08:45 — në kohë për mëngjes në Frankfurt. Ta mbaj?",
                )}
              </div>
            </div>

            <div className="ticket" aria-hidden="true">
              <div className="ticket__main">
                <div className="ticket__band">
                  <TicketScene />
                  <div className="ticket__brand">
                    <span>Pilot</span>
                    <small>{tr("Boarding pass · preview", "Kartë imbarkimi · shembull")}</small>
                  </div>
                  <span className="ticket__flight">LH 001</span>

                  <div className="ticket__route">
                    <div className="ticket__city">
                      <strong>TIA</strong>
                      <span>{tr("Tirana", "Tiranë")}</span>
                    </div>
                    <div className="ticket__path">
                      <svg viewBox="0 0 128 40">
                        <path d="M4 34 Q 64 -6 124 34" />
                      </svg>
                      <span className="ticket__plane"><Plane size={18} strokeWidth={2} /></span>
                      <em>{tr("2h 15m · nonstop", "2o 15m · pa ndalesë")}</em>
                    </div>
                    <div className="ticket__city ticket__city--end">
                      <strong>FRA</strong>
                      <span>Frankfurt</span>
                    </div>
                  </div>
                </div>

                <div className="ticket__grid">
                  <div><small>{tr("Date", "Data")}</small>{tr("Sun 20 Dec", "Die 20 Dhj")}</div>
                  <div><small>{tr("Departs", "Nisja")}</small>06:30</div>
                  <div><small>{tr("Arrives", "Mbërritja")}</small>08:45</div>
                  <div><small>{tr("Seat", "Vendi")}</small>12A <i>{tr("window", "dritare")}</i></div>
                </div>
              </div>

              <div className="ticket__stub">
                <svg className="ticket__stamp" viewBox="0 0 80 80" aria-hidden="true">
                  <defs>
                    <path id="stampCircle" d="M40 40 m-27 0 a27 27 0 1 1 54 0 a27 27 0 1 1 -54 0" />
                  </defs>
                  <circle cx="40" cy="40" r="35" />
                  <circle cx="40" cy="40" r="22" />
                  <text><textPath href="#stampCircle" startOffset="2%">PILOT · TIA ✈ FRA · 2026 ·</textPath></text>
                  <path d="M31 41 l6 6 l13 -14" className="ticket__stamp-tick" />
                </svg>
                <small>{tr("Your call", "Vendos ti")}</small>
                <span className="ticket__yes">{tr("Book it", "Rezervoje")}</span>
                <span className="ticket__no">{tr("Not yet", "Jo ende")}</span>
              </div>
              <span className="ticket__shine" />
            </div>

            <p className="chat-preview__note" aria-hidden="true">
              <Lock size={12} /> {tr("Nothing is booked until you tap “Book it”.", "Asgjë nuk rezervohet derisa të shtypësh “Rezervoje”.")}
            </p>
          </div>
        </div>
      </div>

      <ul className="promise-row" aria-label={tr("What Pilot promises", "Çfarë premton Pilot")}>
        {PROMISES.map(({ icon: Icon, en, sq }) => (
          <li key={en}>
            <Icon size={14} aria-hidden="true" />
            {tr(en, sq)}
          </li>
        ))}
      </ul>
    </section>
  );
}
