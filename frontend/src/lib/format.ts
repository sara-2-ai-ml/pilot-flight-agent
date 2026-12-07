import { getLang, locale, tr } from "../i18n";

const ISO_DATE = /\b(\d{4})-(\d{2})-(\d{2})\b/g;

/** "2026-12-08" -> "Tue, 8 Dec" (adds the year only when it is not the current one). */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number);
  if (!year || !month || !day) return iso;
  const date = new Date(year, month - 1, day);
  const sameYear = year === new Date().getFullYear();
  if (getLang() === "sq") return albanianDate(date, { weekday: true, year: !sameYear });
  return date.toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(sameYear ? {} : { year: "numeric" }),
  }).replace(/^(\w+) /, "$1, ");
}

// Spelled out by hand: not every browser ships Albanian date names (they fall back to US English).
const SQ_DAYS = ["Die", "Hën", "Mar", "Mër", "Enj", "Pre", "Sht"];
const SQ_MONTHS = ["Jan", "Shk", "Mar", "Pri", "Maj", "Qer", "Korr", "Gush", "Sht", "Tet", "Nën", "Dhj"];

/** "Mar, 8 Dhj" / "8 Dhj 2027" */
export function albanianDate(date: Date, { weekday = false, year = false } = {}): string {
  const day = `${date.getDate()} ${SQ_MONTHS[date.getMonth()]}${year ? ` ${date.getFullYear()}` : ""}`;
  return weekday ? `${SQ_DAYS[date.getDay()]}, ${day}` : day;
}

/** "2026-12-08T06:30" -> "06:30" */
export function formatTime(value: string): string {
  const match = value.match(/T(\d{2}:\d{2})/);
  return match ? match[1] : value;
}

/** 135 -> "2h 15m" */
export function formatMinutes(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (!hours) return `${rest}m`;
  return rest ? `${hours}h ${rest}m` : `${hours}h`;
}

/** Clock difference between two local "YYYY-MM-DDTHH:MM" stamps, in minutes (null if unparseable). */
export function clockMinutes(departure: string, arrival: string): number | null {
  const start = new Date(departure);
  let end = new Date(arrival);
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return null;
  if (end <= start) end = new Date(end.getTime() + 24 * 60 * 60 * 1000);
  return Math.round((end.getTime() - start.getTime()) / 60000);
}

/**
 * Flying time, e.g. "2h 15m". Schedule times are local to each airport, so the
 * server's time-zone-aware duration wins; the clock difference is only a fallback.
 */
export function formatDuration(departure: string, arrival: string, durationMinutes?: number | null): string {
  const minutes = durationMinutes ?? clockMinutes(departure, arrival);
  return minutes == null ? "" : formatMinutes(minutes);
}

export function pluralTravelers(count: number): string {
  return `${count} ${count === 1 ? tr("traveler", "udhëtar") : tr("travelers", "udhëtarë")}`;
}

/** Makes agent text human-friendly: no "mock", readable dates, real plurals. */
// The server states the approval in full (it is also the audit text). In the chat the
// card below already shows every detail, so the bubble just says what to do next.
const APPROVAL_LINE = /Booking approval required:[^\n]*?(?:\. (Who's flying\?[^\n]*)|for [^\n]*?\. Confirm to create the reservation\.)/;

function localizedNamesAsk(ask: string): string {
  if (getLang() !== "sq") return ask;
  const count = /the (\d+) full names/.exec(ask)?.[1];
  return count
    ? `Kush udhëton? Më dërgo ${count} emrat e plotë, si në pasaportë.`
    : "Kush udhëton? Më dërgo emrin e plotë, si në pasaportë.";
}

export function humanizeAgentText(text: string): string {
  const localized =
    getLang() === "sq"
      ? text.replace(/Selected flight (\S+) \((\w+) → (\w+)\)\./g, "Zgjodhe fluturimin $1 ($2 → $3).")
      : text;
  return localized
    .replace(APPROVAL_LINE, (_m, ask?: string) =>
      ask
        ? `${tr("Here's your trip — the details are on the card below.", "Ja udhëtimi yt — detajet janë te karta më poshtë.")} ${localizedNamesAsk(ask)}`
        : tr(
            "Here's your trip — check the details on the card below and tap **Pay & book** when you're ready.",
            "Ja udhëtimi yt — kontrollo detajet te karta më poshtë dhe shtyp **Paguaj & rezervo** kur të jesh gati.",
          ),
    )
    .replace(/\b(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})\b/g, (_m, day: string, time: string) => `${formatDate(day)} ${time}`)
    .replace(/\bmock\s+(flights?)\b/gi, "$1")
    .replace(/\b(\d+) passenger\(s\)/g, (_m, n: string) => `${n} ${n === "1" ? "passenger" : "passengers"}`)
    .replace(ISO_DATE, (_m, y: string, mo: string, d: string) => formatDate(`${y}-${mo}-${d}`));
}

/** "Tue 12 Jan" — compact, for tight rows. */
export function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number);
  if (!year || !month || !day) return iso;
  const date = new Date(year, month - 1, day);
  if (getLang() === "sq") return albanianDate(date, { weekday: true }).replace(",", "");
  return date.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}

/** "€159" — whole amounts without decimals. Empty when there is no fare. */
export function formatMoney(amount: number | null | undefined, currency: string | null | undefined): string {
  if (amount == null) return "";
  const symbol = currency === "EUR" ? "€" : currency === "USD" ? "$" : currency === "GBP" ? "£" : `${currency ?? ""} `;
  const value = Number.isInteger(amount) ? amount.toLocaleString(locale()) : amount.toLocaleString(locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${symbol}${value}`;
}

/** A first and last name, as on a passport (mirrors the server check). */
export function isFullName(value: string): boolean {
  const name = value.trim().replace(/\s+/g, " ");
  return name.length >= 2 && name.length <= 80 && name.split(" ").length >= 2 && !/\d/.test(name);
}
