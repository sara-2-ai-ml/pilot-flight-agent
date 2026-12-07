import { ArrowRight, Plane } from "lucide-react";
import type { FlightOptionDto, FlightOptions } from "../types";
import { clockMinutes, formatDate, formatDuration, formatMoney, formatTime, pluralTravelers } from "../lib/format";
import { useI18n } from "../i18n";

type FlightResultsProps = {
  options: FlightOptions;
  disabled: boolean;
  onSelect: (flightId: string) => void;
};

type Text = {
  found: string; flights: (n: number) => string; from: string; to: string; pick: string; perTraveler: string;
  local: string; outbound: string; return: string; eachWay: string; cheapest: string; direct: string;
  select: string; nextDay: string; fare: string; cheapestPick: string;
};

const TEXT: Record<"en" | "sq", Text> = {
  en: {
    found: "I found", flights: (n: number) => (n === 1 ? "flight" : "flights"), from: "from", to: "to",
    pick: "Pick the one that suits you.", perTraveler: "Fares are per traveler.", local: "Times are local to each airport.",
    outbound: "Outbound", return: "Return", eachWay: "Pick one flight each way — nothing is booked until you confirm.",
    cheapest: "Cheapest", direct: "Direct", select: "Select", nextDay: "Arrives the next day", fare: "Per traveler",
    cheapestPick: "The cheapest is marked — the choice is yours.",
  },
  sq: {
    found: "Gjeta", flights: (n: number) => (n === 1 ? "fluturim" : "fluturime"), from: "nga", to: "për në",
    pick: "Zgjidh atë që të përshtatet.", perTraveler: "Çmimet janë për person.", local: "Oraret janë sipas orës lokale të çdo aeroporti.",
    outbound: "Vajtja", return: "Kthimi", eachWay: "Zgjidh një fluturim për çdo drejtim — asgjë nuk rezervohet pa konfirmimin tënd.",
    cheapest: "Më i liri", direct: "Direkt", select: "Zgjidh", nextDay: "Mbërrin të nesërmen", fare: "Për person",
    cheapestPick: "Më i liri është i shënuar — zgjedhja është jotja.",
  },
};

function travelersLabel(count: number, sq: boolean): string {
  return sq ? `${count} ${count === 1 ? "udhëtar" : "udhëtarë"}` : pluralTravelers(count);
}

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
  t,
}: {
  t: Text;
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
      {cheapest && <span className="flight-card__badge">{t.cheapest}</span>}
      <div className="flight-card__times">
        <div>
          <strong>{formatTime(flight.departure_time)}</strong>
          <span>{flight.origin}</span>
        </div>
        <div className="flight-card__line" aria-hidden="true">
          <small>{duration}</small>
          <i />
          <Plane size={13} />
          <small>{t.direct}</small>
        </div>
        <div className="flight-card__arrive">
          <strong>
            {formatTime(flight.arrival_time)}
            {flight.arrival_time.slice(0, 10) > flight.departure_time.slice(0, 10) && (
              <sup title={t.nextDay}>+1</sup>
            )}
          </strong>
          <span>{flight.destination}</span>
        </div>
      </div>
      <div className="flight-card__foot">
        <span className="flight-card__carrier">{flight.carrier}</span>
        <span className="flight-card__id">{flight.id}</span>
        {price && (
          <span className="flight-card__price" title={t.fare}>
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
            {t.select} <ArrowRight size={14} />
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
  // The card is part of the website, so it follows the SQ | EN switch.
  const sq = useI18n().lang === "sq";
  const t = sq ? TEXT.sq : TEXT.en;
  // When the clocks disagree with the real flying time, the route crosses time zones.
  const crossesZones = [...options.outbound, ...options.return].some(
    (flight) =>
      flight.duration_minutes != null &&
      flight.duration_minutes !== clockMinutes(flight.departure_time, flight.arrival_time),
  );
  return (
    <div className="flight-results">
      <p className="flight-results__intro">
        {t.found} <strong>{count} {t.flights(count)}</strong> {t.from} {options.origin} {t.to}{" "}
        {options.destination} · {travelersLabel(options.passengers, sq)}.{" "}
        {options.focus === "cheapest" && cheapestOut ? <strong>{t.cheapestPick}</strong> : t.pick}
        {priced && <span className="flight-results__fare-note"> {t.perTraveler}</span>}
        {crossesZones && <span className="flight-results__fare-note"> {t.local}</span>}
      </p>

      <section aria-label={sq ? "Fluturimet e vajtjes" : "Outbound flights"}>
        <h3 className="flight-results__leg">
          <span>{t.outbound}</span> {options.origin} → {options.destination} · {formatDate(options.date)}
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
              t={t}
            />
          ))}
        </ul>
      </section>

      {roundTrip && (
        <section aria-label={sq ? "Fluturimet e kthimit" : "Return flights"}>
          <h3 className="flight-results__leg">
            <span>{t.return}</span> {options.destination} → {options.origin} · {formatDate(options.return_date)}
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
              t={t}
              />
            ))}
          </ul>
          <p className="flight-results__note">{t.eachWay}</p>
        </section>
      )}
    </div>
  );
}
