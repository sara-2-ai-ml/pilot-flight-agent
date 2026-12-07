import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
  postChatStream,
  type AgentStage,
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
import { getLang, tr, useI18n } from "./i18n";
import "./App.css";

type AuthStatus = "checking" | "signed_out" | "signed_in";

type SendOptions = {
  /** Written by the website, not typed: answer in the chosen site language. */
  generated?: boolean;
  /** What the chat bubble shows, when it differs from the command sent. */
  display?: string;
};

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
  // Re-render everything when the visitor switches SQ | EN.
  useI18n();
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
  const [dailyBudgetUsed, setDailyBudgetUsed] = useState(false);
  // Live progress while a reply is on its way ("Searching flights…").
  const [agentStage, setAgentStage] = useState<AgentStage | null>(null);
  // The landing page is public; signing in is asked for only when the visitor
  // wants Pilot to do something (search, chat, history). The action they tried
  // runs right after they sign in.
  const [loginOpen, setLoginOpen] = useState(false);
  const pendingActionRef = useRef<(() => void) | null>(null);
  const authStatusRef = useRef<AuthStatus>("checking");
  authStatusRef.current = authStatus;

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
      setLoginOpen(false);
      const pending = pendingActionRef.current;
      pendingActionRef.current = null;
      if (pending) {
        // They signed in to do something specific: do it, don't restore an older trip over it.
        pending();
        return;
      }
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
        setLoading(false);
        // Only a session that ended mid-use brings the card up; a first-time visitor
        // (whose /auth/me check is also a 401) just sees the public landing page.
        if (authStatusRef.current === "signed_in") setLoginOpen(true);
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
      setError(err instanceof Error ? err.message : tr("Could not open that conversation.", "Biseda nuk u hap dot."));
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
    (role: ChatMessage["role"], text: string, extras?: Pick<ChatMessage, "flights" | "summary" | "thinking" | "tripClosed">) => {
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
    async (userText: string, summary?: TripSummary, options?: SendOptions) => {
      const trimmed = userText.trim();
      if (!trimmed || loading) return;
      // Messages the website wrote (search form, quick replies, flight buttons) get the
      // answer in the language picked with the SQ | EN switch; typed text keeps its own.
      const generated = !!summary || !!options?.generated;
      const replyLanguage = generated ? getLang() : undefined;

      setLoading(true);
      setError(null);
      pushMessage("user", options?.display ?? trimmed, summary ? { summary } : undefined);
      setStep("chat");
      setChatOpen(true);

      if (pendingApproval && isBookNowIntent(trimmed)) {
        const known = pendingApproval.passengers ?? [];
        if (known.length < (pendingApproval.travelers ?? 1)) {
          pushMessage("agent", tr("Almost there — add each traveler's name on the card first.", "Pothuajse gati — shto emrin e çdo udhëtari te karta më parë."));
          setLoading(false);
          return;
        }
        pushMessage("agent", tr("Perfect — enter your card details on the payment screen.", "Shkëlqyeshëm — vendos të dhënat e kartës te ekrani i pagesës."));
        setLoading(false);
        openCheckout(known);
        return;
      }

      try {
        setAgentStage("received");
        const response = await postChatStream(trimmed, conversationId, setAgentStage, replyLanguage);
        setConversationId(response.conversation_id);
        pushMessage("agent", response.message, {
          ...(response.flight_options ? { flights: response.flight_options } : {}),
          ...(response.thinking ? { thinking: response.thinking } : {}),
          ...(response.trip === null ? { tripClosed: true } : {}),
        });
        if (response.thinking) {
          setAgentMode(response.thinking.mode);
          setDailyBudgetUsed(response.thinking.limited_reason === "daily_budget");
        }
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
        setError(err instanceof Error ? err.message : tr("Request failed", "Kërkesa dështoi"));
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
      setError(err instanceof Error ? err.message : tr("Payment failed", "Pagesa dështoi"));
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
      setError(err instanceof Error ? err.message : tr("Cancel failed", "Anulimi dështoi"));
    } finally {
      setLoading(false);
    }
  };

  /** Run `action` now if signed in; otherwise ask for sign-in first and run it afterwards. */
  const requireSignIn = (action: () => void) => {
    if (authStatus === "signed_in") {
      action();
      return;
    }
    pendingActionRef.current = action;
    setLoginOpen(true);
  };

  const closeLogin = () => {
    pendingActionRef.current = null;
    setLoginOpen(false);
  };

  const openChat = () =>
    requireSignIn(() => {
      setStep("chat");
      setChatOpen(true);
    });

  const handleBookedDone = () => {
    setStep("chat");
    setChatOpen(true);
    setBookingId(null);
    setBookedMessage(null);
  };

  const signedIn = authStatus === "signed_in";
  const authEnabled = me?.auth_enabled !== false;

  return (
    <div className={`app-shell ${showChat ? "app-shell--chat" : ""}`}>
      <div className="hero-bg" aria-hidden="true" />
      <div className={`hero-scrim ${showChat ? "hero-scrim--chat" : ""}`} />

      {!showChat && (
        <>
          <Header
            username={signedIn && authEnabled ? me?.username : null}
            onOpenHistory={signedIn ? () => setHistoryOpen(true) : undefined}
            onSignOut={signedIn && authEnabled ? () => void handleSignOut() : undefined}
            onSignIn={authStatus === "signed_out" ? () => setLoginOpen(true) : undefined}
          />
          <Hero onOpenChat={openChat} />

          <BookingCoupon
            form={form}
            loading={loading && step !== "seats" && step !== "checkout"}
            onChange={(field, value) => setForm((prev) => ({ ...prev, [field]: value }))}
            onSubmit={() => requireSignIn(() => void handleSearch())}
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
          onSend={(text, options) => void sendUserMessage(text, undefined, options)}
          onChooseSeat={() => setStep("seats")}
          onConfirm={openCheckout}
          onCancelApproval={handleCancelApproval}
          selectedSeat={selectedSeat}
          showSeatAction={!!pendingApproval}
          onOpenHistory={() => setHistoryOpen(true)}
          limited={agentMode === "limited"}
          dailyBudgetUsed={dailyBudgetUsed}
          stage={agentStage}
        />
      )}

      {loginOpen && authStatus === "signed_out" && (
        <LoginScreen
          lead={tr("Sign in to search flights with Pilot. Looking around is free.", "Hyr për të kërkuar fluturime me Pilot. Shfletimi është falas.")}
          onSignedIn={(user) => void handleSignedIn(user)}
          onClose={closeLogin}
        />
      )}

      <HistoryDrawer
        open={historyOpen && signedIn}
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
