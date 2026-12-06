import { CalendarDays, Plane, Users } from "lucide-react";
import type { TripSummary } from "../types";
import { formatDate, pluralTravelers } from "../lib/format";

export function TripChip({ summary }: { summary: TripSummary }) {
  const dates = summary.returnDate
    ? `${formatDate(summary.departureDate)} – ${formatDate(summary.returnDate)}`
    : formatDate(summary.departureDate);
  return (
    <div className="trip-chip">
      <span className="trip-chip__route">
        {summary.origin} <Plane size={14} aria-hidden="true" /> {summary.destination}
        {summary.returnDate && <em>round trip</em>}
      </span>
      <span className="trip-chip__meta">
        <span><CalendarDays size={13} aria-hidden="true" /> {dates}</span>
        <span><Users size={13} aria-hidden="true" /> {pluralTravelers(summary.passengers)}</span>
      </span>
    </div>
  );
}
