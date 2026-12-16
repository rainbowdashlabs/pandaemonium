from fastapi import APIRouter

from web.admin import router as admin_router
from web.auth import router as auth_router

router = APIRouter()

api = APIRouter(prefix="/api")
api.include_router(auth_router)
api.include_router(admin_router)

router.include_router(api)
