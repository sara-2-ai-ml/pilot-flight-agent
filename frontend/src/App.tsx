import { useCallback, useEffect, useMemo, useState } from "react";
import {
  buildSearchMessage,
  cancelApproval,
  completeMockCheckout,
  getConversation,
  getMe,
  isBookNowIntent,
  logout,
  onUnauthorized,
  parseSearchMessage,
  postChat,
  type Me,
} from "./api/client";
import { BookingCoupon } from "./components/BookingCoupon";
import { ChatPanel } from "./components/ChatPanel";
import { Header } from "./components/Header";
import { Hero } from "./components/Hero";
import { HistoryDrawer } from "./components/HistoryDrawer";
import { LoginScreen } from "./components/LoginScreen";
import { BookedConfirmation, MockCheckout, type MockCardForm } from "./components/MockCheckout";
import { SeatPicker } from "./components/SeatPicker";
import type { AppStep, BookingForm, ChatMessage, PendingApproval, ThinkingMode, TripSummary } from "./types";
import { AIRPORTS, airportCode } from "./lib/airports";
import "./App.css";

type AuthStatus = "checking" | "signed_out" | "signed_in";

// The open conversation survives a refresh; whether the chat was open is per tab.
const CONVERSATION_KEY = "pilot.conversationId";
const VIEW_KEY = "pilot.view";

function storage(kind: "local" | "session"): Storage | null {
  try {
    return kind === "local" ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

function airportLabel(code: string | null | undefined): string {
  if (!code) return "";
  return AIRPORTS.find((label) => label.endsWith(`(${code})`)) ?? code;
}

const EMPTY_FORM: BookingForm = {
  departure: "",
  arrival: "",
  departureDate: "",
  returnDate: "",
  passengers: "1",
};

function nextId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export default function App() {
  const [form, setForm] = useState<BookingForm>(EMPTY_FORM);
  const [step, setStep] = useState<AppStep>("landing");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [selectedSeat, setSelectedSeat] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [bookingId, setBookingId] = useState<string | null>(null);
  const [bookedMessage, setBookedMessage] = useState<string | null>(null);
  const [authStatus, setAuthStatus] = useState<AuthStatus>("checking");
  const [me, setMe] = useState<Me | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [travelerNames, setTravelerNames] = useState<string[]>([]);
  // Whether the last reply came from Claude or from the built-in rules (limited mode).
  const [agentMode, setAgentMode] = useState<ThinkingMode | null>(null);

  const resetTrip = useCallback(() => {
    setForm(EMPTY_FORM);
    setStep("landing");
    setConversationId(null);
    setMessages([]);
    setPendingApproval(null);
    setSelectedSeat(null);
    setLoading(false);
    setError(null);
    setChatOpen(false);
    setBookingId(null);
    setBookedMessage(null);
    setAgentMode(null);
  }, []);

  /** Reopen a stored conversation exactly as the user left it. */
  const loadConversation = useCallback(async (id: string, openChat: boolean) => {
    const detail = await getConversation(id);
    if (!detail) {
      storage("local")?.removeItem(CONVERSATION_KEY);
      return false;
    }
    setMessages(
      detail.messages.map((entry) => {
        const summary = entry.role === "user" ? parseSearchMessage(entry.text) : null;
        return {
          id: nextId(),
          role: entry.role,
          text: entry.text,
          ...(entry.flight_options ? { flights: entry.flight_options } : {}),
          ...(summary ? { summary } : {}),
        };
      }),
    );
    setConversationId(detail.conversation_id);
    setPendingApproval(detail.pending_approval ?? null);
    setForm({
      departure: airportLabel(detail.trip.origin),
      arrival: airportLabel(detail.trip.destination),
      departureDate: detail.trip.date ?? "",
      returnDate: detail.trip.return_date ?? "",
      passengers: String(detail.trip.passengers ?? 1),
    });
    setSelectedSeat(null);
    setBookingId(null);
    setBookedMessage(null);
    setError(null);
    setStep(openChat ? "chat" : "landing");
    setChatOpen(openChat);
    return true;
  }, []);

  const handleSignedIn = useCallback(
    async (user: Me) => {
      setMe(user);
      setAuthStatus("signed_in");
      const storedId = storage("local")?.getItem(CONVERSATION_KEY);
      if (storedId) {
        try {
          await loadConversation(storedId, storage("session")?.getItem(VIEW_KEY) === "chat");
        } catch {
          // A history hiccup should never block the app; start fresh instead.
        }
      }
    },
    [loadConversation],
  );

  useEffect(() => {
    let cancelled = false;
    getMe()
      .then((user) => {
        if (cancelled) return;
        if (user) void handleSignedIn(user);
        else setAuthStatus("signed_out");
      })
      .catch(() => {
        if (!cancelled) setAuthStatus("signed_out");
      });
    return () => {
      cancelled = true;
    };
  }, [handleSignedIn]);

  // Session expired mid-use (or signed out in another tab): back to the sign-in card.
  useEffect(
    () =>
      onUnauthorized(() => {
        setHistoryOpen(false);
        setMe(null);
        setAuthStatus("signed_out");
      }),
    [],
  );

  useEffect(() => {
    if (conversationId) storage("local")?.setItem(CONVERSATION_KEY, conversationId);
  }, [conversationId]);

  const routeLabel = useMemo(() => {
    const route = pendingApproval?.route;
    if (route) {
      const place = (city: string | null | undefined, code: string) => (city ? `${city} (${code})` : code);
      return `${place(route.origin_city, route.origin)} → ${place(route.destination_city, route.destination)}`;
    }
    const dep = form.departure.trim() || "—";
    const arr = form.arrival.trim() || "—";
    return `${dep} → ${arr}`;
  }, [form.arrival, form.departure, pendingApproval]);

  // Keep the chat visible behind the seat picker so the user never lands back on the home page.
  const showChat = chatOpen && (step === "chat" || step === "seats");

  useEffect(() => {
    // Only once signed in: the first render (still checking the session) must not
    // overwrite where the user was before the refresh.
    if (authStatus === "signed_in") storage("session")?.setItem(VIEW_KEY, showChat ? "chat" : "landing");
  }, [authStatus, showChat]);

  const handleOpenConversation = async (id: string) => {
    setHistoryOpen(false);
    if (id === conversationId) {
      setStep("chat");
      setChatOpen(true);
      return;
    }
    try {
      await loadConversation(id, true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open that conversation.");
    }
  };

  const handleNewTrip = () => {
    storage("local")?.removeItem(CONVERSATION_KEY);
    resetTrip();
    setHistoryOpen(false);
  };

  const handleDeletedConversation = (id: string) => {
    if (id === conversationId) {
      storage("local")?.removeItem(CONVERSATION_KEY);
      resetTrip();
    }
  };

  const handleSignOut = async () => {
    try {
      await logout();
    } finally {
      storage("local")?.removeItem(CONVERSATION_KEY);
      resetTrip();
      setHistoryOpen(false);
      setMe(null);
      setAuthStatus("signed_out");
    }
  };

  const pushMessage = useCallback(
    (role: ChatMessage["role"], text: string, extras?: Pick<ChatMessage, "flights" | "summary" | "thinking">) => {
      setMessages((prev) => [...prev, { id: nextId(), role, text, ...extras }]);
    },
    [],
  );

  const openCheckout = useCallback((passengers?: string[]) => {
    if (!pendingApproval) return;
    if (passengers) setTravelerNames(passengers);
    setStep("checkout");
    setChatOpen(false);
    setError(null);
  }, [pendingApproval]);

  const sendUserMessage = useCallback(
    async (userText: string, summary?: TripSummary) => {
      const trimmed = userText.trim();
      if (!trimmed || loading) return;

      setLoading(true);
      setError(null);
      pushMessage("user", trimmed, summary ? { summary } : undefined);
      setStep("chat");
      setChatOpen(true);

      if (pendingApproval && isBookNowIntent(trimmed)) {
        const known = pendingApproval.passengers ?? [];
        if (known.length < (pendingApproval.travelers ?? 1)) {
          pushMessage("agent", "Almost there — add each traveler's name on the card first.");
          setLoading(false);
          return;
        }
        pushMessage("agent", "Perfect — enter your card details on the payment screen.");
        setLoading(false);
        openCheckout(known);
        return;
      }

      try {
        const response = await postChat(trimmed, conversationId);
        setConversationId(response.conversation_id);
        pushMessage("agent", response.message, {
          ...(response.flight_options ? { flights: response.flight_options } : {}),
          ...(response.thinking ? { thinking: response.thinking } : {}),
        });
        if (response.thinking) setAgentMode(response.thinking.mode);
        if (response.pending_approval) {
          setPendingApproval(response.pending_approval);
          const route = response.pending_approval.route;
          setForm((prev) => ({
            ...prev,
            departure: route.origin_city ? `${route.origin_city} (${route.origin})` : route.origin,
            arrival: route.destination_city
              ? `${route.destination_city} (${route.destination})`
              : route.destination,
            departureDate: route.date || prev.departureDate,
          }));
        } else {
          setPendingApproval(null);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "Request failed");
      } finally {
        setLoading(false);
      }
    },
    [conversationId, loading, openCheckout, pendingApproval, pushMessage],
  );

  const handleSearch = async () => {
    const origin = airportCode(form.departure) ?? form.departure.trim().toUpperCase();
    const destination = airportCode(form.arrival) ?? form.arrival.trim().toUpperCase();
    const passengers = Number(form.passengers) || 1;

    // Same trip as the one already in the chat? Just reopen the conversation —
    // keep the results, the selected flight and any booking in progress.
    const lastTrip = [...messages].reverse().find((message) => message.flights)?.flights;
    const unchanged =
      lastTrip &&
      lastTrip.origin === origin &&
      lastTrip.destination === destination &&
      (lastTrip.date ?? "") === form.departureDate &&
      (lastTrip.return_date ?? "") === (form.returnDate || "") &&
      lastTrip.passengers === passengers;
    if (unchanged) {
      setError(null);
      setStep("chat");
      setChatOpen(true);
      return;
    }

    setPendingApproval(null);
    setSelectedSeat(null);
    setBookingId(null);
    setBookedMessage(null);
    await sendUserMessage(buildSearchMessage(form), {
      origin,
      destination,
      departureDate: form.departureDate,
      returnDate: form.returnDate || undefined,
      passengers,
    });
  };

  const handleBookWithSeat = () => {
    if (!selectedSeat) return;
    setStep("chat");
    setChatOpen(true);
  };

  const handleCheckoutSubmit = async (card: MockCardForm) => {
    if (!conversationId) return;
    setLoading(true);
    setError(null);
    try {
      const response = await completeMockCheckout(
        conversationId,
        card,
        travelerNames.length ? travelerNames : pendingApproval?.passengers,
      );
      setBookingId(response.booking_id);
      setBookedMessage(response.message);
      setPendingApproval(null);
      setStep("booked");
      pushMessage("agent", response.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Payment failed");
    } finally {
      setLoading(false);
    }
  };

  const handleCancelApproval = async () => {
    if (!conversationId) return;
    setLoading(true);
    setError(null);
    try {
      const response = await cancelApproval(conversationId);
      pushMessage("agent", response.message);
      setPendingApproval(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cancel failed");
    } finally {
      setLoading(false);
    }
  };

  const openChat = () => {
    setStep("chat");
    setChatOpen(true);
  };

  const handleBookedDone = () => {
    setStep("chat");
    setChatOpen(true);
    setBookingId(null);
    setBookedMessage(null);
  };

  if (authStatus !== "signed_in") {
    return (
      <div className="app-shell">
        <div className="hero-bg" aria-hidden="true" />
        <div className="hero-scrim" />
        {authStatus === "signed_out" && <LoginScreen onSignedIn={(user) => void handleSignedIn(user)} />}
      </div>
    );
  }

  const authEnabled = me?.auth_enabled !== false;

  return (
    <div className={`app-shell ${showChat ? "app-shell--chat" : ""}`}>
      <div className="hero-bg" aria-hidden="true" />
      <div className={`hero-scrim ${showChat ? "hero-scrim--chat" : ""}`} />

      {!showChat && (
        <>
          <Header
            username={authEnabled ? me?.username : null}
            onOpenHistory={() => setHistoryOpen(true)}
            onSignOut={authEnabled ? () => void handleSignOut() : undefined}
          />
          <Hero onOpenChat={openChat} />

          <BookingCoupon
            form={form}
            loading={loading && step !== "seats" && step !== "checkout"}
            onChange={(field, value) => setForm((prev) => ({ ...prev, [field]: value }))}
            onSubmit={handleSearch}
          />
        </>
      )}

      {showChat && (
        <ChatPanel
          messages={messages}
          loading={loading}
          error={error}
          pendingApproval={pendingApproval}
          onClose={() => {
            setChatOpen(false);
            setStep("landing");
          }}
          onSend={sendUserMessage}
          onChooseSeat={() => setStep("seats")}
          onConfirm={openCheckout}
          onCancelApproval={handleCancelApproval}
          selectedSeat={selectedSeat}
          showSeatAction={!!pendingApproval}
          onOpenHistory={() => setHistoryOpen(true)}
          limited={agentMode === "limited"}
        />
      )}

      <HistoryDrawer
        open={historyOpen}
        activeConversationId={conversationId}
        onClose={() => setHistoryOpen(false)}
        onOpenConversation={(id) => void handleOpenConversation(id)}
        onNewTrip={handleNewTrip}
        onDeleted={handleDeletedConversation}
      />

      {step === "seats" && (
        <SeatPicker
          routeLabel={routeLabel}
          selectedSeat={selectedSeat}
          loading={loading}
          onSelect={setSelectedSeat}
          onBack={() => {
            setStep("chat");
            setChatOpen(true);
          }}
          onContinue={handleBookWithSeat}
        />
      )}

      {step === "checkout" && pendingApproval && (
        <MockCheckout
          pendingApproval={pendingApproval}
          passengers={travelerNames.length ? travelerNames : pendingApproval.passengers ?? []}
          selectedSeat={selectedSeat}
          loading={loading}
          error={error}
          onBack={() => {
            setStep("chat");
            setChatOpen(true);
            setError(null);
          }}
          onSubmit={handleCheckoutSubmit}
        />
      )}

      {step === "booked" && bookedMessage && (
        <BookedConfirmation
          bookingId={bookingId ?? ""}
          message={bookedMessage}
          onDone={handleBookedDone}
        />
      )}
    </div>
  );
}
