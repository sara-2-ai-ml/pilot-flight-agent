export const AIRPORTS = [
  "Tirana (TIA)", "Berlin (BER)", "Frankfurt (FRA)", "Munich (MUC)",
  "Rome (FCO)", "Paris (CDG)", "Brussels (BRU)", "Athens (ATH)", "New York (JFK)",
];

/** Resolves "Paris (CDG)", "cdg" or "Paris" (from the list) to an IATA code; null if unknown. */
export function airportCode(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const inParens = trimmed.match(/\(([A-Za-z]{3})\)\s*$/);
  if (inParens) return inParens[1].toUpperCase();
  if (/^[A-Za-z]{3}$/.test(trimmed)) return trimmed.toUpperCase();
  const fromList = AIRPORTS.find((airport) => airport.toLowerCase().startsWith(trimmed.toLowerCase() + " ("));
  return fromList ? airportCode(fromList) : null;
}
