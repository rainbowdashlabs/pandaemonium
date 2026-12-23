from fastapi import APIRouter

from web.admin import router as admin_router
from web.auth import router as auth_router
from web.builder import router as builder_router
from web.captures import router as captures_router
from web.card_data import router as card_data_router
from web.cards import router as cards_router
from web.collection import router as collection_router
from web.deck_checks import router as deck_checks_router
from web.decks import router as decks_router
from web.pairing import router as pairing_router
from web.recognition import router as recognition_router
from web.scan import router as scan_router
from web.sort_plans import router as sort_plans_router
from web.sorter import router as sorter_router
from web.templates import router as templates_router

router = APIRouter()

api = APIRouter(prefix="/api")
api.include_router(auth_router)
api.include_router(admin_router)
api.include_router(card_data_router)
api.include_router(cards_router)
api.include_router(collection_router)
api.include_router(decks_router)
api.include_router(deck_checks_router)
api.include_router(recognition_router)
api.include_router(scan_router)
api.include_router(pairing_router)
api.include_router(sorter_router)
api.include_router(sort_plans_router)
api.include_router(builder_router)
api.include_router(captures_router)
api.include_router(templates_router)

router.include_router(api)
