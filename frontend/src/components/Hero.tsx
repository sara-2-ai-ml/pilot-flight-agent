import { TicketScene } from "./TicketScene";
import { ArrowRight, Briefcase, Check, Gift, Languages, Lock, Plane, Sun } from "lucide-react";

type HeroProps = { onOpenChat: () => void };

const IDEAS = [
  { icon: Gift, label: "Home to Tirana for Christmas" },
  { icon: Sun, label: "A long weekend in Rome" },
  { icon: Briefcase, label: "Frankfurt for a Monday meeting" },
];

const PROMISES = [
  { icon: Check, label: "You approve every booking" },
  { icon: Languages, label: "Speaks English & Shqip" },
  { icon: Lock, label: "Personal data kept out of logs" },
];

export function Hero({ onOpenChat }: HeroProps) {
  return (
    <section className="hero hero--human">
      <svg className="flight-arc" viewBox="0 0 1200 400" preserveAspectRatio="none" aria-hidden="true">
        <path d="M-20 360 C 300 60, 800 40, 1220 220" />
      </svg>

      <div className="hero-grid">
        <div className="hero-left">
          <p className="hero-hello">Hi, I’m Pilot — your travel companion.</p>
          <h1 className="hero-headline">
            Where to <em>next?</em>
          </h1>
          <p className="hero-copy hero-copy--human">
            Tell me about your trip the way you’d tell a friend. I’ll find the flights, double-check
            the details, and only book when you say yes.
          </p>

          <div className="hero-actions">
            <button type="button" className="pill-btn hero-cta" onClick={onOpenChat}>
              Plan my trip
              <ArrowRight size={18} />
            </button>
          </div>

          <div className="idea-row">
            <span>Try:</span>
            {IDEAS.map(({ icon: Icon, label }) => (
              <button key={label} type="button" className="idea-chip" onClick={onOpenChat}>
                <Icon size={14} aria-hidden="true" />
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="hero-right" id="how-it-works">
          <div className="chat-preview" role="img" aria-label="Example conversation: Pilot finds a morning flight from Tirana to Frankfurt and waits for your yes before booking">
            <div className="chat-preview__msg chat-preview__msg--me" aria-hidden="true">
              Can you get me to Frankfurt on the 20th? Early is fine ☕
            </div>

            <div className="chat-preview__row" aria-hidden="true">
              <span className="chat-preview__avatar"><Plane size={15} /></span>
              <div className="chat-preview__msg chat-preview__msg--pilot">
                Found 3 flights. The <strong>06:30</strong> lands at 08:45 — just in time for breakfast in Frankfurt.
                Shall I hold it for you?
              </div>
            </div>

            <div className="ticket" aria-hidden="true">
              <div className="ticket__main">
                <div className="ticket__band">
                  <TicketScene />
                  <div className="ticket__brand">
                    <span>Pilot</span>
                    <small>Boarding pass · preview</small>
                  </div>
                  <span className="ticket__flight">LH 001</span>

                  <div className="ticket__route">
                    <div className="ticket__city">
                      <strong>TIA</strong>
                      <span>Tirana</span>
                    </div>
                    <div className="ticket__path">
                      <svg viewBox="0 0 128 40">
                        <path d="M4 34 Q 64 -6 124 34" />
                      </svg>
                      <span className="ticket__plane"><Plane size={18} strokeWidth={2} /></span>
                      <em>2h 15m · nonstop</em>
                    </div>
                    <div className="ticket__city ticket__city--end">
                      <strong>FRA</strong>
                      <span>Frankfurt</span>
                    </div>
                  </div>
                </div>

                <div className="ticket__grid">
                  <div><small>Date</small>Sun 20 Dec</div>
                  <div><small>Departs</small>06:30</div>
                  <div><small>Arrives</small>08:45</div>
                  <div><small>Seat</small>12A <i>window</i></div>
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
                <small>Your call</small>
                <span className="ticket__yes">Book it</span>
                <span className="ticket__no">Not yet</span>
              </div>
              <span className="ticket__shine" />
            </div>

            <p className="chat-preview__note" aria-hidden="true">
              <Lock size={12} /> Nothing is booked until you tap “Book it”.
            </p>
          </div>
        </div>
      </div>

      <ul className="promise-row" aria-label="What Pilot promises">
        {PROMISES.map(({ icon: Icon, label }) => (
          <li key={label}>
            <Icon size={14} aria-hidden="true" />
            {label}
          </li>
        ))}
      </ul>
    </section>
  );
}
