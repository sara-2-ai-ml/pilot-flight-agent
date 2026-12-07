"""Natural, customer-facing agent messages — LLM-backed in production."""

from __future__ import annotations

import re
from typing import Any, Protocol

import anthropic

from app.agent.state import AgentState
from app.config import Settings, get_settings
from app.core.claude import DailyBudgetReached, create_message
from app.core.europe_airports import COUNTRY_SQ, city_name, main_cities
from app.core.tracing import trace_span
from app.core.turn_insights import note_fallback
from app.models.agent import Language
from app.models.nlu import TravelSlots

_IATA_TO_LABEL: dict[str, str] = {
    "TIA": "Tirana",
    "FRA": "Frankfurt",
    "MUC": "Munich",
    "CDG": "Paris",
    "JFK": "New York",
    "BRU": "Brussels",
    "ATH": "Athens",
    "SKG": "Thessaloniki",
    "FCO": "Rome",
    "BER": "Berlin",
    "BCN": "Barcelona",
}


_TECHNICAL_IATA = re.compile(
    r"\b(" + "|".join(_IATA_TO_LABEL.keys()) + r")\b",
    re.IGNORECASE,
)
_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_TECHNICAL_HINT = re.compile(r"\b(e\.g\.|p\.sh\.|for example)\b", re.IGNORECASE)

CONVERSATIONAL_SYSTEM_PROMPT = """You are a warm, concise flight concierge chatting with a customer.
Write ONE short reply (1-3 sentences). Sound human, not like a form.

Rules:
- NEVER use IATA airport codes (TIA, FRA, ATH, etc.).
- NEVER use ISO date formats (YYYY-MM-DD).
- Use city and country names people understand.
- Ask only for information listed under "Still needed".
- Match the customer's language when a language hint is provided.
- Pilot only books flights within Europe. Never promise anything outside that.
- Use the recent conversation: don't ask again for something the customer already answered.
- Situation "no_travel_info": the message isn't about a flight (a personal question like
  "where are you?", small talk, something Pilot can't do, or unclear text). Answer honestly in
  ONE short sentence (you are Pilot, a virtual flight assistant — you have no location or body),
  then steer back with ONE concrete next step: what is still needed, or an example request.
  Never pretend to understand something you don't.
Return ONLY the reply text — no JSON, markdown, or bullet lists unless truly necessary."""


class ConversationalPromptGenerator(Protocol):
    def generate(
        self,
        state: AgentState,
        *,
        situation: str,
        origin: str | None = None,
        destination: str | None = None,
        route_label: str | None = None,
    ) -> str:
        """Return a natural customer-facing message."""


def _or_list(items: list[str], *, sq: bool) -> str:
    """["Athinë", "Selanik", "Korfuz"] → "Athinë, Selanik apo Korfuz"."""
    word = " apo " if sq else " or "
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + word + items[-1] if items else ""


def place_label(code: str | None, *, albanian: bool = False) -> str | None:
    """Map an internal IATA code to a human place name for customer messages."""
    if not code:
        return None
    upper = code.upper()
    return city_name(upper, albanian=albanian) or _IATA_TO_LABEL.get(upper, None)


def is_natural_clarification(text: str | None) -> bool:
    """Return True when text looks conversational rather than a technical form prompt."""
    if not text or not text.strip():
        return False
    if _ISO_DATE.search(text):
        return False
    if _TECHNICAL_HINT.search(text):
        return False
    if _TECHNICAL_IATA.search(text):
        return False
    return True


def infer_clarification_situation(
    state: AgentState,
    slots: TravelSlots,
    *,
    origin: str | None = None,
    destination: str | None = None,
) -> str:
    """Pick the conversational template key for the current clarification turn."""
    from app.agent.nlu import mentions_vague_travel_date

    resolved_origin = origin or slots.origin or state.flight_search.origin
    resolved_destination = destination or slots.destination or state.flight_search.destination

    if state.user_context.get("origin_region") and not resolved_origin:
        return "origin_city"
    if state.user_context.get("destination_region") and not resolved_destination:
        return "destination_city"
    if resolved_origin and resolved_destination and mentions_vague_travel_date(state.user_message):
        return "vague_date"
    if resolved_destination and not resolved_origin:
        return "missing_origin"
    if resolved_origin and not resolved_destination:
        return "missing_destination"
    if resolved_origin and resolved_destination and not (
        slots.travel_date or state.flight_search.date
    ):
        return "missing_date"
    if slots.intent == "greeting" or state.user_message.strip().lower() in {
        "hi",
        "hello",
        "hey",
        "pershendetje",
        "përshëndetje",
        "miredita",
        "mirëdita",
    }:
        return "greeting"
    return "missing_route"


class MockConversationalPromptGenerator:
    """Offline-friendly natural prompts for tests — no airport codes or ISO dates."""

    def generate(
        self,
        state: AgentState,
        *,
        situation: str,
        origin: str | None = None,
        destination: str | None = None,
        route_label: str | None = None,
    ) -> str:
        sq = state.language == Language.SQ
        origin = origin or state.flight_search.origin
        destination = destination or state.flight_search.destination
        origin_name = place_label(origin, albanian=sq) or ("qyteti i nisjes" if sq else "your departure city")
        destination_name = place_label(destination, albanian=sq) or ("destinacioni" if sq else "your destination")

        if situation == "suggest_home_origin":
            home_name = place_label(origin, albanian=sq) or origin
            if sq:
                where = f" për në {destination_name}" if destination else ""
                return (
                    f"Zakonisht niseni nga aeroporti {origin} ({home_name}) — ta përdor sërish{where}? "
                    "(po / jo, ose shkruani qytetin)"
                )
            where = f" to {destination_name}" if destination else ""
            return f"You usually fly from {home_name} — use it again{where}? (yes / no, or type a city)"

        if situation == "no_travel_info":
            if origin and not destination:
                next_step = (
                    f"Nisja: {origin_name}. Ku dëshiron të shkosh?"
                    if sq
                    else f"From {origin_name} — where would you like to go?"
                )
            elif destination and not origin:
                next_step = (
                    f"Për {destination_name}, nga do të nisesh?"
                    if sq
                    else f"For {destination_name} — where will you fly from?"
                )
            else:
                next_step = (
                    "Më thuaj p.sh.: «nga Tirana në Romë më 20 dhjetor»."
                    if sq
                    else "Try something like: “Tirana to Rome on 20 December”."
                )
            return (
                "Jam Pilot, asistent virtual për fluturime brenda Evropës — për këtë nuk mund të ndihmoj, "
                f"por për udhëtimin tënd po. {next_step}"
                if sq
                else "I'm Pilot, a virtual assistant for flights within Europe — I can't help with that, "
                f"but I can with your trip. {next_step}"
            )

        if situation == "greeting":
            return (
                "Përshëndetje! Nga po nisni dhe ku dëshironi të shkoni?"
                if sq
                else "Hello! Where are you flying from, and where would you like to go?"
            )
        if situation == "missing_origin":
            dest = destination_name if place_label(destination) else ("atje" if sq else "there")
            return (
                f"Shkëlqyeshëm — për në {dest}! Nga do të niseni?"
                if sq
                else f"Great — heading to {dest}! Where will you be flying from?"
            )
        if situation == "missing_destination":
            origin_name = place_label(origin, albanian=sq) or ("qyteti yt" if sq else "your city")
            return (
                f"Nisja: {origin_name}. Ku dëshironi të shkoni?"
                if sq
                else f"Flying from {origin_name} — where would you like to go?"
            )
        if situation in {"destination_city", "origin_city"}:
            side = "destination" if situation == "destination_city" else "origin"
            country = state.user_context.get(f"{side}_region", "")
            region = (COUNTRY_SQ.get(country, country) if sq else country) or ("atë vend" if sq else "that country")
            choices = _or_list([place_label(code, albanian=sq) or code for code in main_cities(country)], sq=sq)
            if side == "destination":
                if sq:
                    return f"Cilin qytet në {region}" + (f": {choices}?" if choices else "?")
                return f"Which city in {region}" + (f" — {choices}?" if choices else "?")
            if sq:
                return f"Nga cili qytet në {region} do të niseni" + (f": {choices}?" if choices else "?")
            return f"Which city in {region} will you fly from" + (f" — {choices}?" if choices else "?")
        if situation == "missing_date":
            return (
                f"Mirë — {origin_name} → {destination_name}. Cila datë ju përshtatet?"
                if sq
                else f"Got it — {origin_name} to {destination_name}. When would you like to travel?"
            )
        if situation == "vague_date":
            return (
                "Cila ditë këtë muaj ju përshtatet më mirë?"
                if sq
                else "Which day this month works best for you?"
            )
        if situation == "complaint_recovery":
            return (
                "Më vjen keq për konfuzionin. Më thuaj ku dëshiron të shkosh dhe kur, "
                "që të fillojmë nga e para."
                if sq
                else "Sorry about the confusion. Tell me where you'd like to go and when, "
                "and we'll start fresh."
            )
        if situation == "travel_details":
            return (
                f"Mirë — {origin_name} → {destination_name}. "
                "A është vajtje e thjeshtë apo vajtje-ardhje, dhe sa persona udhëtojnë?"
                if sq
                else f"Got it — {origin_name} to {destination_name}. "
                "Will this be one-way or round-trip, and how many passengers?"
            )
        if situation == "preferences":
            return (
                "Ka ndonjë preferencë për kohën e ditës, kompaninë ajrore, ose klasën e udhëtimit?"
                if sq
                else "Any preferences on time of day, airline, or cabin class?"
            )
        if situation == "pricing_unavailable":
            label = route_label or f"{origin_name} to {destination_name}"
            return (
                f"Mund t'ju tregoj oraret e fluturimeve për {label}, "
                "por nuk kam çmime të besueshme. Dëshironi t'i shihni fluturimet sipas orarit?"
                if sq
                else f"I can show you flight schedules for {label}, but I don't have reliable fares. "
                "Would you like to see flights by schedule instead?"
            )
        if situation == "idle_ready":
            return (
                "Jam gati të ndihmoj. Çfarë dëshiron të bëjmë tani?"
                if sq
                else "I'm ready to help. What would you like to do next?"
            )
        return (
            "Ku dëshironi të fluturoni? Më tregoni nisjen dhe destinacionin."
            if sq
            else "Where are you flying from, and where would you like to go?"
        )


class LlmConversationalPromptGenerator:
    """Claude-backed natural phrasing for clarification and guidance messages."""

    def __init__(
        self,
        settings: Settings,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        if not settings.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is required for LLM conversational prompts.")
        self._settings = settings
        self._client = client or anthropic.Anthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.external_llm_timeout_seconds,
        )
        self._fallback = MockConversationalPromptGenerator()

    def generate(
        self,
        state: AgentState,
        *,
        situation: str,
        origin: str | None = None,
        destination: str | None = None,
        route_label: str | None = None,
    ) -> str:
        origin_name = place_label(origin)
        destination_name = place_label(destination)
        still_needed = _still_needed_for_situation(situation)
        history = state.recent_conversation()
        user_prompt = (
            (f"Recent conversation (oldest first):\n{history}\n\n" if history else "")
            + f"Situation: {situation}\n"
            f"Customer message: {state.user_message}\n"
            f"Language hint: {state.language.value}\n"
            f"Known origin: {origin_name or origin or 'unknown'}\n"
            f"Known destination: {destination_name or destination or 'unknown'}\n"
            f"Route context: {route_label or 'none'}\n"
            f"Still needed from customer: {still_needed}\n"
            "Write the next concierge reply."
        )
        try:
            response = create_message(
                self._client,
                self._settings,
                component="phrasing",
                system=CONVERSATIONAL_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                max_tokens=400,
                fast=True,
            )
        except (anthropic.APITimeoutError, TimeoutError, anthropic.APIError, DailyBudgetReached):
            note_fallback("phrasing")
            return self._fallback.generate(
                state,
                situation=situation,
                origin=origin,
                destination=destination,
                route_label=route_label,
            )

        text_blocks = [block.text for block in response.content if block.type == "text"]
        if not text_blocks:
            return self._fallback.generate(
                state,
                situation=situation,
                origin=origin,
                destination=destination,
                route_label=route_label,
            )

        usage = getattr(response, "usage", None)
        if usage is not None:
            state.token_usage += int(getattr(usage, "input_tokens", 0) or 0)
            state.token_usage += int(getattr(usage, "output_tokens", 0) or 0)
        state.llm_call_count += 1

        reply = "".join(text_blocks).strip()
        # A reply cut off mid-sentence ("Nga cili…") is never shown; the template is.
        cut_off = getattr(response, "stop_reason", None) == "max_tokens"
        if not cut_off and is_natural_clarification(reply):
            return reply
        return self._fallback.generate(
            state,
            situation=situation,
            origin=origin,
            destination=destination,
            route_label=route_label,
        )


def _still_needed_for_situation(situation: str) -> str:
    mapping = {
        "greeting": "departure city, destination, and optionally travel date",
        "missing_route": "departure city and destination",
        "missing_origin": "departure city",
        "missing_destination": "destination",
        "destination_city": "destination city in the known country",
        "origin_city": "departure city in the known country",
        "missing_date": "travel date",
        "vague_date": "specific day this month",
        "complaint_recovery": "where they want to go and when",
        "travel_details": "one-way vs round-trip, passenger count, return date if round-trip",
        "preferences": "time of day, airline, cabin class (all optional)",
        "pricing_unavailable": "confirm whether to show flights by schedule instead of price",
        "idle_ready": "what they would like to do next",
        "no_travel_info": "nothing new — answer briefly, then ask for the next missing trip detail",
    }
    return mapping.get(situation, "missing travel details")


def get_conversational_generator(
    *,
    settings: Settings | None = None,
) -> ConversationalPromptGenerator:
    resolved = settings or get_settings()
    if resolved.nlu_use_mock:
        return MockConversationalPromptGenerator()
    if not resolved.anthropic_api_key:
        return MockConversationalPromptGenerator()
    return LlmConversationalPromptGenerator(resolved)


# Replies worth a Claude call; everything else uses the bilingual templates.
CLAUDE_WORDED_SITUATIONS = frozenset({"no_travel_info", "complaint_recovery", "missing_route"})


def generate_agent_message(
    state: AgentState,
    situation: str,
    *,
    origin: str | None = None,
    destination: str | None = None,
    route_label: str | None = None,
    settings: Settings | None = None,
) -> str:
    """Generate a natural customer-facing message for the given situation."""
    # Remember which side of the route this reply asks for, so a bare answer
    # ("ballsh") on the next turn is read as that side.
    home = state.user_context.get("home_airport")
    declined = state.user_context.get("home_airport_declined") == home
    if situation == "missing_origin" and home and not declined and home != (destination or state.flight_search.destination):
        # Pilot remembers where this user usually flies from: offer it, don't assume it.
        situation = "suggest_home_origin"
        origin = home
        state.user_context["home_airport_suggested"] = home
    awaiting = {"missing_origin": "origin", "origin_city": "origin", "suggest_home_origin": "origin"}.get(situation)
    if awaiting is None and situation == "no_travel_info" and destination and not origin:
        awaiting = "origin"
    if awaiting:
        state.user_context["awaiting_slot"] = awaiting
    # Simple, predictable questions ("which date?") come from templates: instant and
    # free. Claude words only replies that need judgement.
    generator = (
        get_conversational_generator(settings=settings)
        if situation in CLAUDE_WORDED_SITUATIONS
        else MockConversationalPromptGenerator()
    )
    with trace_span(
        "conversational_prompt",
        kind="llm",
        situation=situation,
        message=state.user_message,
    ):
        return generator.generate(
            state,
            situation=situation,
            origin=origin,
            destination=destination,
            route_label=route_label,
        )


def resolve_clarification_message(
    state: AgentState,
    slots: TravelSlots,
    *,
    settings: Settings | None = None,
) -> str:
    """Pick or generate the best natural clarification reply for this turn."""
    from app.agent.nlu import _resolved_route_from_slots

    origin, destination = _resolved_route_from_slots(state, slots)
    situation = infer_clarification_situation(
        state,
        slots,
        origin=origin,
        destination=destination,
    )

    if is_natural_clarification(slots.clarification_message) and _matches_language(
        slots.clarification_message or "",
        state.language,
    ):
        return slots.clarification_message or ""

    return generate_agent_message(
        state,
        situation,
        origin=origin,
        destination=destination,
        settings=settings,
    )


def _matches_language(text: str, language: Language) -> bool:
    """Reject turn-local clarification text in the wrong conversation language."""
    lowered = text.lower()
    if language == Language.SQ:
        return any(
            token in lowered
            for token in (
                "dëshir",
                "deshir",
                "cil",
                "ku ",
                "nga ",
                "flutur",
                "udhët",
                "udhet",
                "keni",
                "nisje",
                "kthim",
            )
        )
    if language == Language.EN:
        return any(token in lowered for token in ("where", "which", "when", "would", "flight"))
    return True
