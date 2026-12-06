import { useEffect, useMemo, useState } from "react";
import { Armchair, CreditCard, Plane, UserRound, X } from "lucide-react";
import type { ApprovalFlight, PendingApproval } from "../types";
import { formatDate, formatMoney, formatTime, isFullName, pluralTravelers } from "../lib/format";

type ApprovalCardProps = {
  approval: PendingApproval;
  selectedSeat: string | null;
  onConfirm: (passengers: string[]) => void;
  onChooseSeat: () => void;
  onCancel: () => void;
};

function Leg({ label, flight, currency }: { label: string; flight: ApprovalFlight; currency?: string | null }) {
  const price = formatMoney(flight.price, currency);
  return (
    <div className="approval-leg">
      <span className="approval-leg__label">{label}</span>
      <span className="approval-leg__route">
        {flight.origin} <Plane size={12} aria-hidden="true" /> {flight.destination}
      </span>
      <span>{formatDate(flight.departure_time.slice(0, 10))}</span>
      <span className="approval-leg__time">
        {formatTime(flight.departure_time)} → {formatTime(flight.arrival_time)}
        {flight.arrival_time.slice(0, 10) > flight.departure_time.slice(0, 10) && (
          <sup title="Arrives the next day">+1</sup>
        )}
      </span>
      <span className="approval-leg__id">{flight.id}</span>
      {price && <span className="approval-leg__price">{price}</span>}
    </div>
  );
}

export function ApprovalCard({ approval, selectedSeat, onConfirm, onChooseSeat, onCancel }: ApprovalCardProps) {
  const travelers = approval.travelers ?? 1;
  const known = approval.passengers ?? [];
  const [names, setNames] = useState<string[]>(() => Array.from({ length: travelers }, (_, i) => known[i] ?? ""));
  const [touched, setTouched] = useState(false);

  // Names given in chat arrive with the next reply — show them in the fields.
  useEffect(() => {
    setNames((current) => Array.from({ length: travelers }, (_, i) => known[i] ?? current[i] ?? ""));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [travelers, known.join("|")]);

  const allValid = useMemo(() => names.every(isFullName), [names]);
  const total = formatMoney(approval.total_price, approval.currency);

  const submit = () => {
    setTouched(true);
    if (allValid) onConfirm(names.map((name) => name.trim().replace(/\s+/g, " ")));
  };

  return (
    <div className="approval-card approval-card--large">
      <div className="approval-card__head">
        <p className="approval-title">Ready to book</p>
        <p className="approval-route">
          {approval.route.origin_city ?? approval.route.origin} ({approval.route.origin}) →{" "}
          {approval.route.destination_city ?? approval.route.destination} ({approval.route.destination})
          {approval.return_flight ? " · return" : ""}
        </p>
      </div>

      <div className="approval-legs">
        <Leg label="Out" flight={approval.flight} currency={approval.currency} />
        {approval.return_flight && <Leg label="Back" flight={approval.return_flight} currency={approval.currency} />}
      </div>

      <div className="approval-travelers">
        <p className="approval-travelers__title">
          <UserRound size={14} aria-hidden="true" /> {pluralTravelers(travelers)} · names as on the passport
        </p>
        <div className="approval-travelers__grid">
          {names.map((name, index) => {
            const invalid = touched && !isFullName(name);
            return (
              <label key={index} className={`approval-name ${invalid ? "is-invalid" : ""}`}>
                <span>Traveler {index + 1}</span>
                <input
                  value={name}
                  onChange={(event) =>
                    setNames((current) => current.map((value, i) => (i === index ? event.target.value : value)))
                  }
                  placeholder="First and last name"
                  autoComplete={index === 0 ? "name" : "off"}
                  aria-invalid={invalid}
                />
              </label>
            );
          })}
        </div>
        {touched && !allValid && (
          <p className="approval-travelers__error">Add each traveler's first and last name to continue.</p>
        )}
      </div>

      <div className="approval-foot">
        <div className="approval-total">
          {total ? (
            <>
              <span>Total</span>
              <strong>{total}</strong>
              <small>{pluralTravelers(travelers)}{approval.return_flight ? " · both ways" : ""}</small>
            </>
          ) : (
            <small>Fare shown at payment</small>
          )}
          {selectedSeat && <small className="approval-seat">Seat {selectedSeat}</small>}
        </div>
        <div className="approval-actions approval-actions--large">
          <button type="button" className="pill-btn pill-btn--accent" onClick={submit} aria-disabled={!allValid}>
            <CreditCard size={16} aria-hidden="true" /> Pay & book
          </button>
          <button type="button" className="pill-btn pill-btn--ghost" onClick={onChooseSeat}>
            <Armchair size={16} aria-hidden="true" /> Seat
          </button>
          <button type="button" className="pill-btn pill-btn--ghost" onClick={onCancel}>
            <X size={16} aria-hidden="true" /> Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
