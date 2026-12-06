import { ArrowRight, Plane } from "lucide-react";
import type { FlightOptionDto, FlightOptions } from "../types";
import { clockMinutes, formatDate, formatDuration, formatMoney, formatTime, pluralTravelers } from "../lib/format";

type FlightResultsProps = {
  options: FlightOptions;
  disabled: boolean;
  onSelect: (flightId: string) => void;
};

function cheapestId(flights: FlightOptionDto[]): string | null {
  const priced = flights.filter((flight) => flight.price != null);
  if (priced.length < 2 || priced.length !== flights.length) return null;
  const lowest = Math.min(...priced.map((flight) => flight.price as number));
  const winners = priced.filter((flight) => flight.price === lowest);
  return winners.length === 1 ? winners[0].id : null;
}

function FlightCard({
  flight,
  index,
  selectable,
  disabled,
  cheapest,
  onSelect,
}: {
  flight: FlightOptionDto;
  index: number;
  selectable: boolean;
  disabled: boolean;
  cheapest: boolean;
  onSelect: (flightId: string) => void;
}) {
  const duration = formatDuration(flight.departure_time, flight.arrival_time, flight.duration_minutes);
  const price = formatMoney(flight.price, flight.currency);
  return (
    <li className={`flight-card ${cheapest ? "flight-card--cheapest" : ""}`} style={{ animationDelay: `${index * 70}ms` }}>
      {cheapest && <span className="flight-card__badge">Cheapest</span>}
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
        {price && (
          <span className="flight-card__price" title="Per traveler">
            {price}
          </span>
        )}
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
  const cheapestOut = cheapestId(options.outbound);
  const cheapestBack = cheapestId(options.return);
  const priced = options.outbound.some((flight) => flight.price != null);
  // When the clocks disagree with the real flying time, the route crosses time zones.
  const crossesZones = [...options.outbound, ...options.return].some(
    (flight) =>
      flight.duration_minutes != null &&
      flight.duration_minutes !== clockMinutes(flight.departure_time, flight.arrival_time),
  );
  return (
    <div className="flight-results">
      <p className="flight-results__intro">
        I found <strong>{count} {count === 1 ? "flight" : "flights"}</strong> from {options.origin} to{" "}
        {options.destination} · {pluralTravelers(options.passengers)}. Pick the one that suits you.
        {priced && <span className="flight-results__fare-note"> Fares are per traveler.</span>}
        {crossesZones && <span className="flight-results__fare-note"> Times are local to each airport.</span>}
      </p>

      <section aria-label="Outbound flights">
        <h3 className="flight-results__leg">
          <span>Outbound</span> {options.origin} → {options.destination} · {formatDate(options.date)}
        </h3>
        <ul className="flight-results__list">
          {options.outbound.map((flight, index) => (
            <FlightCard
              key={`out-${flight.id}`}
              flight={flight}
              index={index}
              selectable
              disabled={disabled}
              cheapest={flight.id === cheapestOut}
              onSelect={onSelect}
            />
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
              <FlightCard
                key={`ret-${flight.id}`}
                flight={flight}
                index={index}
                selectable
                disabled={disabled}
                cheapest={flight.id === cheapestBack}
                onSelect={onSelect}
              />
            ))}
          </ul>
          <p className="flight-results__note">Pick one flight each way — nothing is booked until you confirm.</p>
        </section>
      )}
    </div>
  );
}
