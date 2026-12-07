"""What Pilot remembers about the signed-in user — visible and erasable.

GET /me/preferences      → {"home_airport": "TIA", "home_airport_city": "Tirana", "searches": 4}
DELETE /me/preferences   → forget everything (204)
"""

from fastapi import APIRouter, Depends, Response

from app.agent.preferences import get_preference_store
from app.api.auth import current_user
from app.auth.store import AuthUser
from app.core.europe_airports import city_name

router = APIRouter(prefix="/me", tags=["preferences"])


@router.get("/preferences")
def read_preferences(user: AuthUser = Depends(current_user)) -> dict[str, object]:
    prefs = get_preference_store().get(user.id)
    home = prefs.home_airport
    return {
        "home_airport": home,
        "home_airport_city": city_name(home),
        "searches": prefs.searches,
    }


@router.delete("/preferences", status_code=204)
def forget_preferences(user: AuthUser = Depends(current_user)) -> Response:
    get_preference_store().forget(user.id)
    return Response(status_code=204)
