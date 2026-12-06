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
};

export type PendingApproval = {
  action: string;
  step_id: string;
  worker: string;
  conversation_id: string;
  passenger: string;
  route: ApprovalRoute;
  flight: ApprovalFlight;
};

export type FlightOptionDto = {
  id: string;
  origin: string;
  destination: string;
  departure_time: string;
  arrival_time: string;
  carrier: string;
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
};

export type TripSummary = {
  origin: string;
  destination: string;
  departureDate: string;
  returnDate?: string;
  passengers: number;
};

export type ChatResponse = {
  trace_id: string;
  conversation_id: string;
  message: string;
  pending_approval?: PendingApproval | null;
  flight_options?: FlightOptions | null;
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
};

export type AppStep = "landing" | "chat" | "seats" | "checkout" | "booked";

export type MockCheckoutResponse = {
  trace_id: string;
  conversation_id: string;
  message: string;
  success: boolean;
  booking_id: string;
};
