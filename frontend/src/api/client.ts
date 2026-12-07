import { airportCode } from "../lib/airports";
import type {
  ApprovalResponse,
  BookingForm,
  ChatResponse,
  ConversationDetail,
  ConversationListItem,
  MockCheckoutResponse,
  TripListItem,
} from "../types";

const API_BASE = import.meta.env.VITE_API_URL ?? "/api";

/** Thrown when the session is missing or expired — the app shows the sign-in screen. */
export class UnauthorizedError extends Error {
  constructor(message = "Please sign in to continue.") {
    super(message);
    this.name = "UnauthorizedError";
  }
}

type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();

export function onUnauthorized(listener: Listener): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

/** fetch with the session cookie, JSON headers, and one place to notice a 401. */
async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...init,
    headers: init.body ? { "Content-Type": "application/json", ...init.headers } : init.headers,
  });
  if (response.status === 401 && !path.startsWith("/auth/login")) {
    unauthorizedListeners.forEach((listener) => listener());
    throw new UnauthorizedError(await parseError(response));
  }
  return response;
}

async function parseError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string };
    return body.detail ?? `Request failed (${response.status})`;
  } catch {
    return `Request failed (${response.status})`;
  }
}

export function buildSearchMessage(form: BookingForm): string {
  const searchValue = (value: string) => airportCode(value) ?? value.trim();
  const dep = searchValue(form.departure);
  const arr = searchValue(form.arrival);
  const date = form.departureDate.trim();
  const passengers = form.passengers.trim() || "1";
  const returnDate = form.returnDate.trim();

  if (returnDate) {
    return `Find flights from ${dep} to ${arr} on ${date} round-trip returning ${returnDate} for ${passengers} passenger(s).`;
  }
  return `Find flights from ${dep} to ${arr} on ${date} one-way for ${passengers} passenger(s).`;
}

export function buildBookMessage(seat: string, email: string): string {
  const contact = email.trim() ? ` Contact: ${email.trim()}.` : "";
  return `Book the first flight in seat ${seat}.${contact}`;
}

export function agentMessageHasFlightResults(message: string): boolean {
  return /Found \d+ (mock|live) flights from/i.test(message);
}

export function isBookNowIntent(message: string): boolean {
  const text = message.toLowerCase();
  return (
    /\b(book now|beje book|beje rezervimin|rezervo tani|pay now)\b/.test(text) ||
    (/\b(book|rezervo)\b/.test(text) && /\b(tani|now)\b/.test(text))
  );
}

export async function completeMockCheckout(
  conversationId: string,
  card: {
    cardholderName: string;
    cardNumber: string;
    expiry: string;
    cvc: string;
  },
  passengers?: string[],
): Promise<MockCheckoutResponse> {
  const response = await apiFetch("/checkout/complete", {
    method: "POST",
    body: JSON.stringify({
      conversation_id: conversationId,
      cardholder_name: card.cardholderName,
      card_number: card.cardNumber,
      expiry: card.expiry,
      cvc: card.cvc,
      passengers,
    }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  return response.json() as Promise<MockCheckoutResponse>;
}

/** The language to answer in; sent only for messages the website wrote itself. */
export type ReplyLanguage = "en" | "sq";

export async function postChat(
  message: string,
  conversationId?: string | null,
  replyLanguage?: ReplyLanguage,
): Promise<ChatResponse> {
  const response = await apiFetch("/chat", {
    method: "POST",
    body: JSON.stringify({
      message,
      conversation_id: conversationId ?? undefined,
      reply_language: replyLanguage,
    }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  return response.json() as Promise<ChatResponse>;
}

/** What Pilot is doing while a reply is on its way (from POST /chat/stream). */
export type AgentStage = "received" | "understanding" | "planning" | "searching" | "phrasing";

/**
 * Same as postChat, but reports live progress through `onStage` while Pilot works.
 * The final body is identical to POST /chat. Falls back to postChat when the server
 * has no streaming endpoint (older backend) — never after the request was accepted.
 */
export async function postChatStream(
  message: string,
  conversationId: string | null | undefined,
  onStage: (stage: AgentStage) => void,
  replyLanguage?: ReplyLanguage,
): Promise<ChatResponse> {
  const response = await apiFetch("/chat/stream", {
    method: "POST",
    headers: { Accept: "text/event-stream" },
    body: JSON.stringify({ message, conversation_id: conversationId ?? undefined, reply_language: replyLanguage }),
  });
  if (response.status === 404 || response.status === 405) {
    return postChat(message, conversationId, replyLanguage);
  }
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  if (!response.body) {
    throw new Error("The reply could not be read. Please try again.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value ?? new Uint8Array(), { stream: !done });
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      boundary = buffer.indexOf("\n\n");
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7).trim();
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (!data) continue;
      const payload = JSON.parse(data) as Record<string, unknown>;
      if (event === "status") onStage(payload.stage as AgentStage);
      else if (event === "done") return payload as unknown as ChatResponse;
      else if (event === "error") throw new Error(String(payload.detail ?? "Something went wrong."));
    }
    if (done) break;
  }
  throw new Error("The reply was interrupted. Please try again.");
}

export async function confirmApproval(conversationId: string): Promise<ApprovalResponse> {
  const response = await apiFetch("/approvals/confirm", {
    method: "POST",
    body: JSON.stringify({ conversation_id: conversationId }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  return response.json() as Promise<ApprovalResponse>;
}

export async function cancelApproval(conversationId: string): Promise<ApprovalResponse> {
  const response = await apiFetch("/approvals/cancel", {
    method: "POST",
    body: JSON.stringify({ conversation_id: conversationId }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  return response.json() as Promise<ApprovalResponse>;
}

// -- sign-in ------------------------------------------------------------------

export type Me = { username: string; auth_enabled: boolean };

export async function getMe(): Promise<Me | null> {
  try {
    const response = await apiFetch("/auth/me");
    if (!response.ok) return null;
    return (await response.json()) as Me;
  } catch (err) {
    if (err instanceof UnauthorizedError) return null;
    throw err;
  }
}

export async function login(username: string, password: string): Promise<Me> {
  const response = await apiFetch("/auth/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) {
    throw new Error(await parseError(response));
  }
  return response.json() as Promise<Me>;
}

export async function logout(): Promise<void> {
  await apiFetch("/auth/logout", { method: "POST" });
}

// -- history ------------------------------------------------------------------

export async function listConversations(): Promise<ConversationListItem[]> {
  const response = await apiFetch("/conversations");
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<ConversationListItem[]>;
}

/** null when the conversation no longer exists (deleted, or not yours). */
export async function getConversation(conversationId: string): Promise<ConversationDetail | null> {
  const response = await apiFetch(`/conversations/${encodeURIComponent(conversationId)}`);
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<ConversationDetail>;
}

export async function deleteConversation(conversationId: string): Promise<void> {
  const response = await apiFetch(`/conversations/${encodeURIComponent(conversationId)}`, { method: "DELETE" });
  if (!response.ok && response.status !== 404) throw new Error(await parseError(response));
}

export async function listTrips(): Promise<TripListItem[]> {
  const response = await apiFetch("/trips");
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<TripListItem[]>;
}

/** Turn a stored search request back into the trip chip it was sent from. */
export function parseSearchMessage(text: string): {
  origin: string;
  destination: string;
  departureDate: string;
  returnDate?: string;
  passengers: number;
} | null {
  const match = text.match(
    /^Find flights from (\S+) to (\S+) on (\d{4}-\d{2}-\d{2}) (?:one-way|round-trip returning (\d{4}-\d{2}-\d{2})) for (\d+) passenger\(s\)\.$/,
  );
  if (!match) return null;
  return {
    origin: match[1],
    destination: match[2],
    departureDate: match[3],
    returnDate: match[4] || undefined,
    passengers: Number(match[5]) || 1,
  };
}

export async function cancelTrip(bookingId: string): Promise<{ trip: TripListItem; message: string }> {
  const response = await apiFetch(`/trips/${encodeURIComponent(bookingId)}/cancel`, { method: "POST" });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<{ trip: TripListItem; message: string }>;
}

/** What Pilot has learned about this user (their usual departure airport). */
export type UserPreferences = {
  home_airport: string | null;
  home_airport_city: string | null;
  searches: number;
};

export async function getPreferences(): Promise<UserPreferences> {
  const response = await apiFetch("/me/preferences");
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<UserPreferences>;
}

export async function forgetPreferences(): Promise<void> {
  const response = await apiFetch("/me/preferences", { method: "DELETE" });
  if (!response.ok) throw new Error(await parseError(response));
}
