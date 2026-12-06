const ISO_DATE = /\b(\d{4})-(\d{2})-(\d{2})\b/g;

/** "2026-12-08" -> "Tue, 8 Dec" (adds the year only when it is not the current one). */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number);
  if (!year || !month || !day) return iso;
  const date = new Date(year, month - 1, day);
  const sameYear = year === new Date().getFullYear();
  return date.toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(sameYear ? {} : { year: "numeric" }),
  }).replace(/^(\w+) /, "$1, ");
}

/** "2026-12-08T06:30" -> "06:30" */
export function formatTime(value: string): string {
  const match = value.match(/T(\d{2}:\d{2})/);
  return match ? match[1] : value;
}

/** Duration between two "YYYY-MM-DDTHH:MM" stamps, e.g. "2h 15m". */
export function formatDuration(departure: string, arrival: string): string {
  const start = new Date(departure);
  let end = new Date(arrival);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return "";
  if (end <= start) end = new Date(end.getTime() + 24 * 60 * 60 * 1000);
  const minutes = Math.round((end.getTime() - start.getTime()) / 60000);
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours}h ${rest}m` : `${hours}h`;
}

export function pluralTravelers(count: number): string {
  return `${count} ${count === 1 ? "traveler" : "travelers"}`;
}

/** Makes agent text human-friendly: no "mock", readable dates, real plurals. */
export function humanizeAgentText(text: string): string {
  return text
    .replace(/\b(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})\b/g, (_m, day: string, time: string) => `${formatDate(day)} ${time}`)
    .replace(/\bmock\s+(flights?)\b/gi, "$1")
    .replace(/\b(\d+) passenger\(s\)/g, (_m, n: string) => `${n} ${n === "1" ? "passenger" : "passengers"}`)
    .replace(ISO_DATE, (_m, y: string, mo: string, d: string) => formatDate(`${y}-${mo}-${d}`));
}
