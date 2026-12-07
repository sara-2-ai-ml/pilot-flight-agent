"""API route aggregation."""

from fastapi import APIRouter

from app.api.approvals import router as approvals_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.checkout import router as checkout_router
from app.api.conversations import router as conversations_router
from app.api.health import router as health_router
from app.api.preferences import router as preferences_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(preferences_router)
api_router.include_router(conversations_router)
api_router.include_router(chat_router)
api_router.include_router(approvals_router)
api_router.include_router(checkout_router)
