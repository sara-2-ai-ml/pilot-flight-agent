import { ArrowLeft, CheckCircle2, CreditCard, TriangleAlert } from "lucide-react";
import { FormEvent, useState } from "react";
import type { PendingApproval } from "../types";
import { formatDate, formatMoney, formatTime, pluralTravelers } from "../lib/format";

export type MockCardForm = {
  cardholderName: string;
  cardNumber: string;
  expiry: string;
  cvc: string;
};

type MockCheckoutProps = {
  pendingApproval: PendingApproval;
  passengers: string[];
  selectedSeat: string | null;
  loading: boolean;
  error: string | null;
  onBack: () => void;
  onSubmit: (form: MockCardForm) => void;
};

export function MockCheckout({
  pendingApproval,
  passengers,
  selectedSeat,
  loading,
  error,
  onBack,
  onSubmit,
}: MockCheckoutProps) {
  const [form, setForm] = useState<MockCardForm>({
    cardholderName: passengers[0] ?? "",
    cardNumber: "",
    expiry: "",
    cvc: "",
  });

  const fillTestCard = () => {
    const nextYear = String((new Date().getFullYear() + 2) % 100).padStart(2, "0");
    setForm((prev) => ({
      ...prev,
      cardholderName: prev.cardholderName || "Test Traveler",
      cardNumber: "4242 4242 4242 4242",
      expiry: `12/${nextYear}`,
      cvc: "123",
    }));
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    onSubmit(form);
  };

  const routeLabel = `${pendingApproval.route.origin} → ${pendingApproval.route.destination}`;

  return (
    <div className="checkout-overlay">
      <div className="checkout-panel glass-panel">
        <div className="checkout-header">
          <button type="button" className="icon-btn" onClick={onBack} aria-label="Back">
            <ArrowLeft size={18} />
          </button>
          <div>
            <p className="checkout-eyebrow">Mock payment</p>
            <h2>Complete your booking</h2>
          </div>
        </div>

        {error && <div className="banner banner--error">{error}</div>}

        <div className="checkout-layout">
          <aside className="checkout-summary">
            <p className="summary-label">Trip summary</p>
            <h3>{routeLabel}</h3>
            <dl className="summary-meta">
              <div>
                <dt>Out</dt>
                <dd>
                  {formatDate(pendingApproval.flight.departure_time.slice(0, 10))} ·{" "}
                  {formatTime(pendingApproval.flight.departure_time)} · {pendingApproval.flight.id}
                </dd>
              </div>
              {pendingApproval.return_flight && (
                <div>
                  <dt>Back</dt>
                  <dd>
                    {formatDate(pendingApproval.return_flight.departure_time.slice(0, 10))} ·{" "}
                    {formatTime(pendingApproval.return_flight.departure_time)} · {pendingApproval.return_flight.id}
                  </dd>
                </div>
              )}
              <div>
                <dt>{pluralTravelers(passengers.length || pendingApproval.travelers || 1)}</dt>
                <dd>{passengers.join(", ")}</dd>
              </div>
              {selectedSeat && (
                <div>
                  <dt>Seat</dt>
                  <dd>{selectedSeat}</dd>
                </div>
              )}
            </dl>
            {pendingApproval.total_price != null && (
              <p className="checkout-total">
                <span>Total</span>
                <strong>{formatMoney(pendingApproval.total_price, pendingApproval.currency)}</strong>
              </p>
            )}
            <p className="checkout-note">Demo only — no real charge.</p>
          </aside>

          <form className="checkout-form" onSubmit={handleSubmit}>
            <div className="checkout-form-title">
              <CreditCard size={18} />
              <span>Card details</span>
            </div>

            <div className="checkout-warning" role="note">
              <TriangleAlert size={16} aria-hidden="true" />
              <div>
                <strong>Demo payment — do not enter a real card.</strong>
                <span>Nothing is charged and no airline ticket is issued. Pilot keeps only the last 4 digits.</span>
                <button type="button" className="checkout-warning__fill" onClick={fillTestCard} disabled={loading}>
                  Use the test card
                </button>
              </div>
            </div>

            <label className="checkout-field">
              <span>Name on card</span>
              <input
                type="text"
                value={form.cardholderName}
                onChange={(e) => setForm((prev) => ({ ...prev, cardholderName: e.target.value }))}
                placeholder="Jane Doe"
                autoComplete="off"
                required
                disabled={loading}
              />
            </label>

            <label className="checkout-field">
              <span>Card number</span>
              <input
                type="text"
                inputMode="numeric"
                value={form.cardNumber}
                onChange={(e) => setForm((prev) => ({ ...prev, cardNumber: e.target.value }))}
                placeholder="4242 4242 4242 4242"
                autoComplete="off"
                required
                disabled={loading}
              />
            </label>

            <div className="checkout-row">
              <label className="checkout-field">
                <span>Expiry</span>
                <input
                  type="text"
                  value={form.expiry}
                  onChange={(e) => setForm((prev) => ({ ...prev, expiry: e.target.value }))}
                  placeholder="MM/YY"
                  autoComplete="off"
                  required
                  disabled={loading}
                />
              </label>
              <label className="checkout-field">
                <span>CVC</span>
                <input
                  type="text"
                  inputMode="numeric"
                  value={form.cvc}
                  onChange={(e) => setForm((prev) => ({ ...prev, cvc: e.target.value }))}
                  placeholder="123"
                  autoComplete="off"
                  required
                  disabled={loading}
                />
              </label>
            </div>

            <button type="submit" className="pill-btn pill-btn--accent pill-btn--block" disabled={loading}>
              {loading
                ? "Processing…"
                : `Pay ${formatMoney(pendingApproval.total_price, pendingApproval.currency) || ""} & confirm`.replace("  ", " ")}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}

type BookedConfirmationProps = {
  bookingId: string;
  message: string;
  onDone: () => void;
};

export function BookedConfirmation({ bookingId, message, onDone }: BookedConfirmationProps) {
  return (
    <div className="checkout-overlay">
      <div className="checkout-panel glass-panel booked-panel">
        <div className="booked-icon">
          <CheckCircle2 size={48} strokeWidth={1.5} />
        </div>
        <p className="checkout-eyebrow">All set</p>
        <h2>Booked!</h2>
        <p className="booked-message">{message}</p>
        {bookingId && <p className="booked-ref">Reference: {bookingId}</p>}
        <button type="button" className="pill-btn pill-btn--accent pill-btn--block" onClick={onDone}>
          Done
        </button>
      </div>
    </div>
  );
}
