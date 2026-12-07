import { CalendarDays, Plane, Users } from "lucide-react";
import type { TripSummary } from "../types";
import { formatDate, pluralTravelers } from "../lib/format";
import { useI18n } from "../i18n";

export function TripChip({ summary }: { summary: TripSummary }) {
  const { tr } = useI18n();
  const dates = summary.returnDate
    ? `${formatDate(summary.departureDate)} – ${formatDate(summary.returnDate)}`
    : formatDate(summary.departureDate);
  return (
    <div className="trip-chip">
      <span className="trip-chip__route">
        {summary.origin} <Plane size={14} aria-hidden="true" /> {summary.destination}
        {summary.returnDate && <em>{tr("round trip", "vajtje-ardhje")}</em>}
      </span>
      <span className="trip-chip__meta">
        <span><CalendarDays size={13} aria-hidden="true" /> {dates}</span>
        <span><Users size={13} aria-hidden="true" /> {pluralTravelers(summary.passengers)}</span>
      </span>
    </div>
  );
}
