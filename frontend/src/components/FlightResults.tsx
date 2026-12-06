import { ArrowRight, Plane } from "lucide-react";
import type { FlightOptionDto, FlightOptions } from "../types";
import { formatDate, formatDuration, formatTime, pluralTravelers } from "../lib/format";

type FlightResultsProps = {
  options: FlightOptions;
  disabled: boolean;
  onSelect: (flightId: string) => void;
};

function FlightCard({
  flight,
  index,
  selectable,
  disabled,
  onSelect,
}: {
  flight: FlightOptionDto;
  index: number;
  selectable: boolean;
  disabled: boolean;
  onSelect: (flightId: string) => void;
}) {
  const duration = formatDuration(flight.departure_time, flight.arrival_time);
  return (
    <li className="flight-card" style={{ animationDelay: `${index * 70}ms` }}>
      <div className="flight-card__times">
        <div>
          <strong>{formatTime(flight.departure_time)}</strong>
          <span>{flight.origin}</span>
        </div>
        <div className="flight-card__line" aria-hidden="true">
          <small>{duration}</small>
          <i />
          <Plane size={13} />
          <small>Direct</small>
        </div>
        <div className="flight-card__arrive">
          <strong>
            {formatTime(flight.arrival_time)}
            {flight.arrival_time.slice(0, 10) > flight.departure_time.slice(0, 10) && (
              <sup title="Arrives the next day">+1</sup>
            )}
          </strong>
          <span>{flight.destination}</span>
        </div>
      </div>
      <div className="flight-card__foot">
        <span className="flight-card__carrier">{flight.carrier}</span>
        <span className="flight-card__id">{flight.id}</span>
        {selectable && (
          <button
            type="button"
            className="flight-card__select"
            disabled={disabled}
            onClick={() => onSelect(flight.id)}
            aria-label={`Select flight ${flight.id}, departs ${formatTime(flight.departure_time)}`}
          >
            Select <ArrowRight size={14} />
          </button>
        )}
      </div>
    </li>
  );
}

export function FlightResults({ options, disabled, onSelect }: FlightResultsProps) {
  const roundTrip = options.return.length > 0;
  const count = options.outbound.length;
  return (
    <div className="flight-results">
      <p className="flight-results__intro">
        I found <strong>{count} {count === 1 ? "flight" : "flights"}</strong> from {options.origin} to{" "}
        {options.destination} · {pluralTravelers(options.passengers)}. Pick the one that suits you.
      </p>

      <section aria-label="Outbound flights">
        <h3 className="flight-results__leg">
          <span>Outbound</span> {options.origin} → {options.destination} · {formatDate(options.date)}
        </h3>
        <ul className="flight-results__list">
          {options.outbound.map((flight, index) => (
            <FlightCard key={`out-${flight.id}`} flight={flight} index={index} selectable disabled={disabled} onSelect={onSelect} />
          ))}
        </ul>
      </section>

      {roundTrip && (
        <section aria-label="Return flights">
          <h3 className="flight-results__leg">
            <span>Return</span> {options.destination} → {options.origin} · {formatDate(options.return_date)}
          </h3>
          <ul className="flight-results__list">
            {options.return.map((flight, index) => (
              <FlightCard key={`ret-${flight.id}`} flight={flight} index={index} selectable={false} disabled onSelect={onSelect} />
            ))}
          </ul>
          <p className="flight-results__note">Choose your outbound flight first — I'll confirm the return with you.</p>
        </section>
      )}
    </div>
  );
}
