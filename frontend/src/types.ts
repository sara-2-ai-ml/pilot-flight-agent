export type BookingForm = {
  departure: string;
  arrival: string;
  departureDate: string;
  returnDate: string;
  passengers: string;
};

export type ApprovalRoute = {
  origin: string;
  destination: string;
  date: string;
  origin_city?: string | null;
  destination_city?: string | null;
};

export type ApprovalFlight = {
  id: string;
  carrier: string;
  origin: string;
  destination: string;
  departure_time: string;
  arrival_time: string;
  price?: number | null;
};

export type PendingApproval = {
  action: string;
  step_id: string;
  worker: string;
  conversation_id: string;
  passenger: string;
  route: ApprovalRoute;
  flight: ApprovalFlight;
  return_flight?: ApprovalFlight | null;
  travelers?: number;
  passengers?: string[];
  currency?: string | null;
  total_price?: number | null;
};

export type FlightOptionDto = {
  id: string;
  origin: string;
  destination: string;
  departure_time: string;
  arrival_time: string;
  carrier: string;
  price?: number | null;
  currency?: string | null;
  duration_minutes?: number | null;
};

export type FlightOptions = {
  origin: string | null;
  destination: string | null;
  date: string | null;
  return_date: string | null;
  trip_type: string | null;
  passengers: number;
  outbound: FlightOptionDto[];
  return: FlightOptionDto[];
  /** "sq" when the customer writes Albanian: the card is shown in Albanian. */
  language?: string | null;
  /** "cheapest" when the customer asked about price: the cheapest is pointed out, never picked. */
  focus?: "cheapest" | null;
};

export type TripSummary = {
  origin: string;
  destination: string;
  departureDate: string;
  returnDate?: string;
  passengers: number;
};

export type ThinkingMode = "claude" | "limited" | "offline";

export type ThinkingStep = {
  id: string;
  worker: string;
  action: string;
  status: "pending" | "in_progress" | "completed" | "failed" | "skipped";
};

export type Thinking = {
  mode: ThinkingMode;
  /** Set when limited: "daily_budget" = today's Claude budget for the demo is used up. */
  limited_reason?: "daily_budget";
  fallbacks: ("understanding" | "planning" | "phrasing")[];
  understood: {
    source: "claude" | "rules" | null;
    intent: string | null;
    dialogue_act: string | null;
    slots: {
      origin?: string;
      destination?: string;
      travel_date?: string;
      return_date?: string;
      trip_type?: string;
      passengers?: number;
      time_of_day?: string;
      traveler_names?: number;
    };
  };
  plan: {
    source: "claude" | "rules" | null;
    status: string;
    steps: ThinkingStep[];
  };
  tools: { tool: string; action: string; status: string; error_code?: string }[];
  safety: { input_checked: boolean; awaiting_approval: boolean; reply_redacted: boolean };
  latency_ms: number;
  /** One entry per Claude call this turn, in order. */
  calls?: ClaudeCall[];
  /** Estimated Claude cost of this reply, and of the whole conversation so far (USD). */
  cost_usd?: number;
  conversation_cost_usd?: number;
};

export type ClaudeCall = {
  step: string;
  ms: number;
  model: string | null;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
};

export type ChatResponse = {
  trace_id: string;
  conversation_id: string;
  message: string;
  pending_approval?: PendingApproval | null;
  flight_options?: FlightOptions | null;
  trip?: { origin: string; destination: string } | null;
  thinking?: Thinking | null;
};

export type ApprovalResponse = {
  trace_id: string;
  conversation_id: string;
  message: string;
  success: boolean;
};

export type ChatMessage = {
  id: string;
  role: "user" | "agent" | "system";
  text: string;
  flights?: FlightOptions;
  summary?: TripSummary;
  thinking?: Thinking;
  /** The server said there is no current trip any more (new trip, or nothing listed). */
  tripClosed?: boolean;
};

export type AppStep = "landing" | "chat" | "seats" | "checkout" | "booked";

export type MockCheckoutResponse = {
  trace_id: string;
  conversation_id: string;
  message: string;
  success: boolean;
  booking_id: string;
};

export type TranscriptEntry = {
  role: "user" | "agent";
  text: string;
  at: string;
  flight_options?: FlightOptions | null;
};

export type TripRecord = {
  booking_id: string;
  flight_id: string;
  origin: string;
  destination: string;
  origin_city?: string | null;
  destination_city?: string | null;
  departure_time: string;
  arrival_time: string;
  passenger: string;
  booked_at: string;
  passengers?: string[];
  return_flight_id?: string | null;
  return_booking_id?: string | null;
  return_departure_time?: string | null;
  return_arrival_time?: string | null;
  total_price?: number | null;
  currency?: string | null;
  status?: "confirmed" | "cancelled";
  cancelled_at?: string | null;
};

export type TripListItem = TripRecord & { conversation_id: string };

export type ConversationStatus = "booked" | "awaiting_approval" | "flights_found" | "planning";

export type ConversationListItem = {
  conversation_id: string;
  title: string;
  subtitle?: string | null;
  status: ConversationStatus;
  updated_at: string;
  message_count: number;
};

export type ConversationDetail = {
  conversation_id: string;
  title: string;
  status: ConversationStatus;
  messages: TranscriptEntry[];
  pending_approval?: PendingApproval | null;
  trip: {
    origin?: string | null;
    destination?: string | null;
    date?: string | null;
    return_date?: string | null;
    passengers?: number | null;
  };
  trips: TripRecord[];
};
